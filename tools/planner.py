from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Sequence

from .contracts import ContractError, load_yaml, validate_capability
from .inventory import InventoryReport
from .phases import normalize_phase_in, phase_tables, phase_validation_error
from .workflow_registry import WorkflowRegistryError, load_workflow


@dataclass(frozen=True)
class CapabilityRecord:
    path: Path
    metadata: dict[str, Any]

    @property
    def capability_id(self) -> str:
        return str(self.metadata["id"])


@dataclass
class CapabilityRegistry:
    workflow: str = ""
    root: Path | None = None
    records: list[CapabilityRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass(frozen=True)
class PlanStep:
    capability_id: str
    title: str
    workflow: str
    phase: str
    skill: str
    produces: tuple[str, ...]
    required: tuple[str, ...]
    optional_available: tuple[str, ...]
    optional_missing: tuple[str, ...]
    reason: str
    side_effect: bool
    action_class: str
    reuse_artifacts: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()


@dataclass
class PlanReport:
    goal: str
    scope_id: str
    available_inputs: list[str] = field(default_factory=list)
    steps: list[PlanStep] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.blockers


@dataclass
class _PlanningState:
    selected: list[CapabilityRecord]
    available_types: set[str]

    def clone(self) -> _PlanningState:
        return _PlanningState(list(self.selected), set(self.available_types))


def load_capabilities(root: Path, workflow: str | None = None) -> CapabilityRegistry:
    root = root.resolve()
    registry = CapabilityRegistry(root=root)
    workflows_root = root / "workflows"
    if workflow is not None:
        if Path(workflow).name != workflow or workflow in {"", ".", ".."}:
            registry.errors.append(f"invalid workflow id: {workflow}")
            return registry
        search_root = workflows_root / workflow
        if not search_root.is_dir():
            registry.errors.append(f"workflow pack does not exist: {workflow}")
            return registry
        registry.workflow = workflow
    else:
        packs = sorted(
            path
            for path in workflows_root.iterdir()
            if path.is_dir() and any(path.glob("capabilities/*.yaml"))
        ) if workflows_root.is_dir() else []
        if len(packs) > 1:
            names = ", ".join(path.name for path in packs)
            registry.errors.append(
                f"multiple workflow packs found; select one of: {names}"
            )
            return registry
        if not packs:
            registry.errors.append("no workflow capabilities found")
            return registry
        search_root = packs[0]
        registry.workflow = search_root.name

    try:
        workflow_record = load_workflow(root, registry.workflow)
    except WorkflowRegistryError as exc:
        registry.errors.append(str(exc))
        return registry
    registered_phases = tuple(phase.name for phase in workflow_record.phases)

    records_by_id: dict[str, CapabilityRecord] = {}
    for path in sorted(search_root.glob("capabilities/*.yaml")):
        relative_path = path.relative_to(root)
        try:
            capability = load_yaml(path)
        except ContractError as exc:
            registry.errors.append(str(exc))
            continue
        capability_errors = validate_capability(capability)
        if not capability_errors:
            if capability["workflow"] != registry.workflow:
                capability_errors.append(
                    f"workflow must match pack {registry.workflow}"
                )
            try:
                phase_error = phase_validation_error(
                    str(capability["workflow"]),
                    str(capability["phase"]),
                    registered_phases=registered_phases,
                )
            except WorkflowRegistryError as exc:
                phase_error = str(exc)
            if phase_error:
                capability_errors.append(f"phase {phase_error}")
            skill_path = root / "skills" / str(capability["skill"]) / "SKILL.md"
            if not skill_path.is_file():
                capability_errors.append(
                    f"skill does not exist: skills/{capability['skill']}/SKILL.md"
                )
        if capability_errors:
            registry.errors.extend(
                f"{relative_path}: {error}" for error in capability_errors
            )
            continue
        capability_id = capability["id"]
        if capability_id in records_by_id:
            first = records_by_id[capability_id].path
            registry.errors.append(
                f"duplicate capability id {capability_id}: {first} and {relative_path}"
            )
            continue
        record = CapabilityRecord(path=relative_path, metadata=capability)
        records_by_id[capability_id] = record
        registry.records.append(record)
    if not registry.records and not registry.errors:
        registry.errors.append(f"no capabilities found in workflow pack {registry.workflow}")
    return registry


def build_plan(
    *,
    goal: str,
    scope_id: str,
    inventory: InventoryReport,
    registry: CapabilityRegistry,
    chosen_inputs: Sequence[str] = (),
) -> PlanReport:
    report = PlanReport(goal=goal, scope_id=scope_id)
    if inventory.errors:
        report.blockers.extend(f"inventory: {error}" for error in inventory.errors)
        return report
    if registry.errors:
        report.blockers.extend(f"capability registry: {error}" for error in registry.errors)
        return report

    scope_records = [
        record for record in inventory.records if record.scope_id == scope_id
    ]
    preferred: dict[str, str] = {}
    for reference in chosen_inputs:
        chosen = next(
            (
                record
                for record in scope_records
                if f"{record.artifact_id}@{record.revision}" == reference
            ),
            None,
        )
        if chosen is None or chosen.effective_status != "ready":
            report.blockers.append(f"chosen input is not a ready artifact in {scope_id}: {reference}")
            continue
        preferred[chosen.artifact_type] = reference
    ready_types = {
        record.artifact_type
        for record in scope_records
        if record.effective_status == "ready"
    }
    report.available_inputs = sorted(ready_types)
    producers: dict[str, list[CapabilityRecord]] = {}
    for capability in registry.records:
        for artifact_type in capability.metadata["produces"]:
            producers.setdefault(artifact_type, []).append(capability)

    def resolve(
        artifact_type: str,
        state: _PlanningState,
        stack: tuple[str, ...],
    ) -> list[str]:
        if artifact_type in state.available_types:
            return []
        if artifact_type in stack:
            return ["capability dependency cycle: " + " -> ".join((*stack, artifact_type))]
        candidates = producers.get(artifact_type, [])
        if not candidates:
            return [
                f"missing external input {artifact_type} for scope {scope_id}; "
                "no capability produces it"
            ]
        if len(candidates) > 1:
            names = ", ".join(sorted(item.capability_id for item in candidates))
            return [f"multiple capabilities produce {artifact_type}: {names}"]
        capability = candidates[0]
        next_stack = (*stack, artifact_type)
        requires = capability.metadata.get("requires", {})
        for required_type in requires.get("all", []):
            blockers = resolve(required_type, state, next_stack)
            if blockers:
                return blockers

        any_types = requires.get("any", [])
        if any_types and not (set(any_types) & state.available_types):
            successful_states: list[_PlanningState] = []
            alternative_blockers: list[str] = []
            for alternative in any_types:
                trial = state.clone()
                blockers = resolve(alternative, trial, next_stack)
                if blockers:
                    alternative_blockers.extend(blockers)
                else:
                    successful_states.append(trial)
            if not successful_states:
                options = ", ".join(any_types)
                details = "; ".join(dict.fromkeys(alternative_blockers))
                return [f"none of the alternative inputs are available ({options}): {details}"]
            best = min(successful_states, key=lambda item: len(item.selected))
            state.selected = best.selected
            state.available_types = best.available_types

        if capability.capability_id not in {
            item.capability_id for item in state.selected
        }:
            state.selected.append(capability)
        state.available_types.update(capability.metadata["produces"])
        return []

    state = _PlanningState(selected=[], available_types=set(ready_types))
    report.blockers.extend(resolve(goal, state, ()))
    if report.blockers:
        return report

    selected_for_goal = {item.capability_id for item in state.selected}
    optional_phases: set[str] = set()
    if state.selected:
        if registry.root is None:
            report.blockers.append("capability registry root is unavailable")
            return report
        workflow_record = load_workflow(registry.root, registry.workflow)
        phases = tuple(phase.name for phase in workflow_record.phases)
        gates = [dict(phase.gate) for phase in workflow_record.phases]
        optional_phases = {
            phase.name for phase in workflow_record.phases if phase.gate.get("optional")
        }

        canonical_phases, alias_table = phase_tables(registry.root)

        def phase_index(capability: CapabilityRecord) -> int:
            return phases.index(
                normalize_phase_in(
                    str(capability.metadata["phase"]),
                    registry.workflow,
                    canonical_phases=canonical_phases,
                    aliases=alias_table,
                )
            )

        by_phase: dict[int, list[CapabilityRecord]] = {}
        for item in registry.records:
            by_phase.setdefault(phase_index(item), []).append(item)
        covered = {phase_index(item) for item in state.selected}
        # A run starts at the first phase of the workflow, and every phase gate
        # requires its predecessor to have passed, so the route has to include
        # each phase up to the goal even when its artifacts already exist.
        first, last = 0, max(covered)
        ordered: list[CapabilityRecord] = []
        for index in range(first, last + 1):
            if index not in covered:
                ordered.extend(by_phase.get(index, []))
                continue
            for item in by_phase.get(index, []):
                outputs = set(item.metadata["produces"])
                if item.capability_id not in selected_for_goal and outputs and outputs <= ready_types:
                    ordered.append(item)
            ordered.extend(item for item in state.selected if phase_index(item) == index)
        state.selected = ordered

    available = set(ready_types)
    produced_by_plan = {
        artifact_type
        for capability in state.selected
        for artifact_type in capability.metadata["produces"]
    }
    for capability in state.selected:
        metadata = capability.metadata
        outputs = tuple(metadata["produces"])
        required = tuple(metadata.get("requires", {}).get("all", []))
        optional = tuple(metadata.get("optional", []))
        existing = {
            record.artifact_type: record.effective_status
            for record in scope_records
            if record.artifact_type in outputs
        }
        non_ready = {
            artifact_type: status
            for artifact_type, status in existing.items()
            if status != "ready" and artifact_type not in ready_types
        }
        missing_outputs = [item for item in outputs if item not in existing]
        bound_inputs: list[str] = []
        for required_type in required:
            if required_type in produced_by_plan:
                continue
            candidates = sorted(
                f"{record.artifact_id}@{record.revision}"
                for record in scope_records
                if record.artifact_type == required_type
                and record.effective_status == "ready"
            )
            if len(candidates) > 1:
                chosen = preferred.get(required_type)
                if chosen in candidates:
                    bound_inputs.append(str(chosen))
                else:
                    report.blockers.append(
                        f"multiple ready {required_type} artifacts for scope {scope_id}: "
                        f"{', '.join(candidates)}; pass --input id@revision to choose one"
                    )
            elif candidates:
                bound_inputs.extend(candidates)
        reason_parts: list[str] = []
        reuse_artifacts: list[str] = []
        for artifact_type in outputs:
            choices = [
                f"{record.artifact_id}@{record.revision}"
                for record in scope_records
                if record.artifact_type == artifact_type and record.effective_status == "ready"
            ]
            if len(choices) > 1:
                chosen = preferred.get(artifact_type)
                if chosen in choices:
                    reuse_artifacts.append(str(chosen))
                else:
                    report.blockers.append(
                        f"multiple ready {artifact_type} artifacts for scope {scope_id}: "
                        f"{', '.join(sorted(choices))}; pass --input id@revision to choose one"
                    )
            elif choices:
                reuse_artifacts.extend(choices)
        if reuse_artifacts:
            reason_parts.append("reuse " + ", ".join(reuse_artifacts))
        if non_ready:
            reason_parts.append("regenerate " + ", ".join(
                f"{artifact_type} ({status})"
                for artifact_type, status in sorted(non_ready.items())
            ))
        if missing_outputs:
            reason_parts.append("produce missing " + ", ".join(missing_outputs))
        reason = "; ".join(reason_parts) or "complete phase prerequisite"
        if capability.capability_id not in selected_for_goal:
            gate = gates[phase_index(capability)]
            note = f"gate phase {metadata['phase']} before the goal"
            if gate.get("optional"):
                note += (
                    f" (optional: record optional_skip:{metadata['phase']}: "
                    "or produce its artifacts)"
                )
            reason = f"{note}; {reason}" if reason_parts else note
        report.steps.append(
            PlanStep(
                capability_id=capability.capability_id,
                title=str(metadata["title"]),
                workflow=str(metadata["workflow"]),
                phase=str(metadata["phase"]),
                skill=str(metadata["skill"]),
                produces=outputs,
                required=required,
                optional_available=tuple(item for item in optional if item in available),
                optional_missing=tuple(item for item in optional if item not in available),
                reason=reason,
                inputs=tuple(bound_inputs),
                side_effect=bool(metadata["side_effect"]),
                action_class=str(metadata["action_class"]),
                reuse_artifacts=tuple(reuse_artifacts),
            )
        )
        available.update(outputs)

    # An optional phase whose outputs nothing downstream needs can be closed with
    # an explicit skip note instead of producing the artifact. Say so in the plan,
    # otherwise a skipped execution looks like a missing obligation.
    needed_later: set[str] = {goal}
    for position in range(len(report.steps) - 1, -1, -1):
        step = report.steps[position]
        if step.phase in optional_phases and not (set(step.produces) & needed_later):
            reason = (
                f"optional phase: record optional_skip:{step.phase}: or produce "
                f"its artifacts; {step.reason}"
                if step.reason != "complete phase prerequisite"
                else f"optional phase: record optional_skip:{step.phase}: or produce its artifacts"
            )
            report.steps[position] = replace(step, reason=reason)
        needed_later.update(step.required)
    return report
