from __future__ import annotations

try:  # imported as ``tools.<module>``
    from .errors import AgentNextError
except ImportError:  # imported as a flat module (scripts, tests)
    from errors import AgentNextError

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from .phases import normalize_phase, phase_doc_path, workflow_readme_path
from .artifacts import planned_input_entry
from .inventory import load_inventory
from .planner import CapabilityRecord
from .knowledge import KnowledgeError, load_proposals, record_proposals
from .paths import project_workspace, require_safe_run_id, resolve_run_dir
from .jsonio import file_lock, write_json_atomic
from .artifact_record import ArtifactRecordError, reconcile
from .run_access import (
    RunAccessError,
    apply_evidence,
    check_run_project,
    load_run_for,
    profile_for_run,
    run_state_path as access_run_state_path,
    update_run,
)
from .run_state import (
    append_event,
    default_state,
    load_state as load_run_state,
    run_scope_error,
    sha256_file,
    unique,
    upsert_by_id,
)
from .stage_gate import (
    ROUTER_SKILL,
    check_state,
    load_phase_rules,
    write_gate_result,
)


class LifecycleError(AgentNextError):
    """Raised when a generic run cannot be prepared safely."""


@dataclass(frozen=True)
class RunPreparation:
    state_path: Path
    state: dict[str, Any]


def required_skills_for(
    capability: CapabilityRecord, *, root: Path | None = None
) -> list[str]:
    metadata = capability.metadata
    entry = str(metadata["workflow"])
    try:
        phase = normalize_phase(str(metadata["phase"]), entry, root=root)
    except ValueError as exc:
        raise LifecycleError(str(exc)) from exc
    rule = load_phase_rules(root).get((entry, phase), {})
    skills = [ROUTER_SKILL, *rule.get("required_skills", [])]
    capability_skill = str(metadata["skill"])
    if capability_skill not in skills:
        skills.append(capability_skill)
    if rule.get("required_skills_any") and not any(
        skill in skills for skill in rule["required_skills_any"]
    ):
        skills.append(str(rule["required_skills_any"][0]))
    return list(dict.fromkeys(skills))


def prepare_run(
    *,
    root: Path,
    profile: dict[str, Any],
    capability: CapabilityRecord,
    run_id: str,
    tracks: Sequence[str],
    goal: str = "",
    scope_id: str = "",
) -> RunPreparation:
    root = root.resolve()
    try:
        require_safe_run_id(run_id)
    except ValueError as exc:
        raise LifecycleError(str(exc)) from exc
    declared_tracks = set((profile.get("project") or {}).get("tracks") or ())
    if len(set(tracks)) != len(tracks):
        raise LifecycleError("run tracks must be unique")
    if declared_tracks and (not tracks or set(tracks) - declared_tracks):
        raise LifecycleError("run tracks must be declared by the project")

    metadata = capability.metadata
    entry = str(metadata["workflow"])
    try:
        phase = normalize_phase(str(metadata["phase"]), entry, root=root)
        workflow_path = workflow_readme_path(entry, root=root)
        workflow_rules = load_phase_rules(root)
    except ValueError as exc:
        raise LifecycleError(str(exc)) from exc
    workspace = project_workspace(root, profile["project"]["id"], profile)
    try:
        existing_run = resolve_run_dir(root, run_id, profile=profile)
    except ValueError as exc:
        raise LifecycleError(str(exc)) from exc
    state_path = (
        existing_run / "state.json"
        if existing_run is not None
        else workspace / "runs" / run_id / "state.json"
    )
    with file_lock(state_path):
        is_new = not state_path.exists()
        if state_path.exists():
            try:
                state = load_run_state(state_path, run_id)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                raise LifecycleError(f"invalid run state: {exc}") from exc
            existing_project = str(state.get("project_id", ""))
            if existing_project and existing_project != profile["project"]["id"]:
                raise LifecycleError(
                    f"run {run_id} belongs to project {existing_project}, not {profile['project']['id']}"
                )
        else:
            state = default_state(run_id)

        planned = {step.get("capability_id") for step in state.get("plan", []) or []}
        if planned and capability.capability_id not in planned:
            raise LifecycleError(
                f"capability {capability.capability_id} is not part of the recorded plan; "
                f"replan with plan --run-id {run_id}"
            )
        scope_error = run_scope_error(state, scope_id)
        if scope_error:
            raise LifecycleError(scope_error)
        if state.get("entry") and state["entry"] != entry and state.get("plan_scope"):
            raise LifecycleError(f"run {run_id} follows workflow {state['entry']}, not {entry}")

        state["project_id"] = profile["project"]["id"]
        state["tracks"] = list(tracks)
        previous_capability = str(state.get("current_capability", "")).strip()
        state["entry"] = entry
        state["workflow"] = workflow_path
        state["phase"] = phase
        state["current_capability"] = capability.capability_id
        if goal:
            state["goal"] = goal
        state.setdefault("goal", "")
        state.setdefault("plan", [])
        state.setdefault("events", [])
        if any(
            rule.get("require_release_scope_tracks")
            for (workflow_id, _phase), rule in workflow_rules.items()
            if workflow_id == entry
        ):
            state["release_scope_tracks"] = list(tracks)

        if is_new:
            append_event(
                state,
                "run_prepared",
                capability=capability.capability_id,
                phase=phase,
                details=f"workflow {entry}",
            )
        elif previous_capability != capability.capability_id:
            append_event(
                state,
                "capability_changed",
                capability=capability.capability_id,
                phase=phase,
            )

        try:
            required_skills = required_skills_for(capability, root=root)
        except ValueError as exc:
            raise LifecycleError(str(exc)) from exc
        state["required_skills"] = required_skills
        state["loaded_skills"] = required_skills
        receipts = []
        for skill in required_skills:
            logical_path = Path("skills") / skill / "SKILL.md"
            absolute_path = root / logical_path
            if not absolute_path.is_file():
                raise LifecycleError(f"required skill does not exist: {logical_path}")
            absolute_path.read_text(encoding="utf-8")
            receipts.append(
                {
                    "skill": skill,
                    "path": logical_path.as_posix(),
                    "sha256": sha256_file(absolute_path),
                    "supports_phase": phase,
                }
            )
        other_receipts = [
            item
            for item in state.get("skill_receipts", [])
            if item.get("supports_phase") != phase
        ]
        state["skill_receipts"] = [*other_receipts, *receipts]
        reused_references = unique([
            reference for step in state["plan"] if step["phase"] == phase
            for reference in step.get("reuse_artifacts", [])
        ])
        pinned_inputs = [
            reference for step in state["plan"]
            if step.get("capability_id") == capability.capability_id
            for reference in step.get("inputs", [])
        ]
        references = unique([*reused_references, *pinned_inputs])
        if references:
            inventory = load_inventory(root, profile)
            if inventory.errors:
                raise LifecycleError("invalid inventory: " + "; ".join(inventory.errors))
            available = {
                f"{record.artifact_id}@{record.revision}": record
                for record in inventory.records
                if record.effective_status == "ready" and record.scope_id == state.get("plan_scope")
            }
            missing = [reference for reference in references if reference not in available]
            if missing:
                raise LifecycleError("planned artifacts are no longer ready; replan: " + ", ".join(missing))
            owned_ids = {
                item["id"] for item in state.get("artifacts", [])
                if item.get("producer_phase") != "Registered Ready Input"
            }
            inputs = [
                planned_input_entry(available[reference]) for reference in reused_references
                if available[reference].artifact_id not in owned_ids
            ]
            state["artifacts"] = upsert_by_id(state.get("artifacts", []), inputs)
        write_json_atomic(state_path, state)
        return RunPreparation(state_path=state_path.relative_to(root), state=state)


def run_state_path(root: Path, run_id: str, *, profile: dict[str, Any] | None = None) -> Path:
    """Locate ``outputs/<project>/runs/<run-id>/state.json`` and nothing else."""

    try:
        return access_run_state_path(root, run_id, profile=profile)
    except RunAccessError as exc:
        raise LifecycleError(str(exc)) from exc


def load_run(
    root: Path, run_id: str, *, profile: dict[str, Any] | None = None
) -> tuple[Path, dict[str, Any]]:
    try:
        return load_run_for(root, run_id, profile=profile)
    except RunAccessError as exc:
        raise LifecycleError(str(exc)) from exc


def run_status(
    root: Path, run_id: str, *, profile: dict[str, Any] | None = None
) -> tuple[dict[str, Any], list[str]]:
    path, state = load_run(root, run_id, profile=profile)
    effective_profile = profile or profile_for_run(root, path, state)
    return state, check_state(state, strict_phase=True, repo_root=root, profile=effective_profile)


def explain_run(
    root: Path, run_id: str, *, profile: dict[str, Any] | None = None
) -> dict[str, Any]:
    state, blockers = run_status(root, run_id, profile=profile)
    entry = str(state.get("entry", ""))
    phase = str(state.get("phase", ""))
    return {
        "run_id": run_id,
        "project_id": state.get("project_id"),
        "tracks": state.get("tracks", []),
        "workflow": state.get("workflow"),
        "phase": phase,
        "phase_doc": phase_doc_path(entry, phase, root=root),
        "required_skills": state.get("required_skills", []),
        "artifacts": state.get("artifacts", []),
        "blockers": blockers,
    }


def record_run_evidence(
    *,
    root: Path,
    run_id: str,
    knowledge_used: Sequence[str],
    knowledge_plan_status: str | None,
    knowledge_plan_summary: str | None,
    knowledge_plan_evidence: Sequence[str],
    notes: Sequence[str],
    knowledge_proposal_files: Sequence[Path] = (),
    repositories: Sequence[str] = (),
    repository_evidence: Sequence[str] = (),
    required_environment: Sequence[str] = (),
    checked_environment: Sequence[str] = (),
    environment_target: str | None = None,
    confirmations: Sequence[str] = (),
    traceability: Sequence[str] = (),
    profile: dict[str, Any] | None = None,
) -> Path:
    """Apply one evidence update to a run, refusing runs of other projects."""

    try:
        path = access_run_state_path(root, run_id, profile=profile)
        with update_run(root, run_id, profile=profile) as state:
            parts = apply_evidence(
                state,
                knowledge_used=knowledge_used,
                knowledge_plan_status=knowledge_plan_status,
                knowledge_plan_summary=knowledge_plan_summary,
                knowledge_plan_evidence=knowledge_plan_evidence,
                notes=notes,
                repositories=repositories,
                repository_evidence=repository_evidence,
                required_environment=required_environment,
                checked_environment=checked_environment,
                environment_target=environment_target,
                confirmations=confirmations,
                traceability=traceability,
            )
            if knowledge_proposal_files:
                try:
                    record_proposals(
                        state,
                        load_proposals(root, knowledge_proposal_files, profile=profile),
                    )
                except KnowledgeError as exc:
                    raise LifecycleError(str(exc)) from exc
                parts.append(f"proposals +{len(knowledge_proposal_files)}")
            append_event(
                state,
                "evidence_recorded",
                phase=str(state.get("phase", "")) or None,
                details=", ".join(part for part in parts if part) or "no new evidence",
            )
    except RunAccessError as exc:
        raise LifecycleError(str(exc)) from exc
    return path


def plan_target_errors(
    *,
    root: Path,
    run_id: str,
    project_id: str | None = None,
    workflow_id: str | None = None,
    scope_id: str = "",
    profile: dict[str, Any] | None = None,
) -> list[str]:
    """Return why a plan cannot be recorded on this run; empty when it fits.

    A plan is derived from a Project Profile and a workflow pack, so it may only
    be stored on a run prepared from the same pair. Nothing is written here: the
    caller can report the mismatch and leave the state file untouched.
    """
    try:
        _path, state = load_run_for(root, run_id, profile=profile)
    except RunAccessError as exc:
        return [str(exc)]
    return plan_target_errors_for_state(
        state,
        run_id=run_id,
        project_id=project_id,
        workflow_id=workflow_id,
        scope_id=scope_id,
    )


def plan_target_errors_for_state(
    state: dict[str, Any],
    *,
    run_id: str,
    project_id: str | None = None,
    workflow_id: str | None = None,
    scope_id: str = "",
) -> list[str]:
    """Return why a plan cannot be recorded on this state; empty when it fits."""

    errors: list[str] = []
    existing_project = str(state.get("project_id", ""))
    if project_id and existing_project != project_id:
        errors.append(f"run {run_id} belongs to project {existing_project}, not {project_id}")
    existing_workflow = str(state.get("entry", ""))
    if workflow_id and existing_workflow != workflow_id:
        errors.append(
            f"run {run_id} follows workflow {existing_workflow}, not {workflow_id}"
        )
    scope_error = run_scope_error(state, scope_id)
    if scope_error:
        errors.append(scope_error)
    return errors


def record_plan(
    *,
    root: Path,
    run_id: str,
    goal: str,
    steps: Sequence[dict[str, Any]],
    scope_id: str = "",
    project_id: str | None = None,
    workflow_id: str | None = None,
    profile: dict[str, Any] | None = None,
) -> Path:
    """Persist a computed plan on the run so later phases can show the route."""

    try:
        path = access_run_state_path(root, run_id, profile=profile)
        with update_run(root, run_id, profile=profile) as state:
            errors = plan_target_errors_for_state(
                state,
                run_id=run_id,
                project_id=project_id,
                workflow_id=workflow_id,
                scope_id=scope_id,
            )
            if errors:
                raise LifecycleError("; ".join(errors))
            state["goal"] = goal
            state["plan"] = list(steps)
            state["plan_scope"] = scope_id or state.get("plan_scope", "")
            planned_refs = {
                ref for step in steps for ref in step.get("reuse_artifacts", [])
            }
            state["artifacts"] = [
                item
                for item in state.get("artifacts", [])
                if "inventory_revision" not in item
                or f"{item['id']}@{item['inventory_revision']}" in planned_refs
            ]
            append_event(
                state,
                "goal_set",
                phase=str(state.get("phase", "")) or None,
                details=f"{len(steps)} step(s) for {goal}"
                + (f" in scope {scope_id}" if scope_id else ""),
            )
    except RunAccessError as exc:
        raise LifecycleError(str(exc)) from exc
    return path


def gate_run(root: Path, run_id: str, profile: dict[str, Any] | None = None) -> list[str]:
    path = run_state_path(root, run_id, profile=profile)
    with file_lock(path):
        try:
            state = load_run_state(path, run_id)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise LifecycleError(f"invalid run state: {exc}") from exc
        try:
            check_run_project(state, profile, run_id=run_id)
        except RunAccessError as exc:
            raise LifecycleError(str(exc)) from exc
        effective_profile = profile or profile_for_run(root, path, state)
        try:
            reconcile(state, root=root, profile=effective_profile, run_id=run_id)
        except ArtifactRecordError as exc:
            raise LifecycleError(str(exc)) from exc
        try:
            errors = check_state(state, strict_phase=True, repo_root=root, profile=effective_profile)
        except ValueError as exc:
            raise LifecycleError(str(exc)) from exc
        write_gate_result(path, state, errors, promote_artifacts=True, repo_root=root)
        return errors
