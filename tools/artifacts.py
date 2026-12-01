from __future__ import annotations

try:  # imported as ``tools.<module>``
    from .errors import AgentNextError
except ImportError:  # imported as a flat module (scripts, tests)
    from errors import AgentNextError

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from .artifact_frontmatter import ARTIFACT_SPECS
from .artifact_record import (
    ArtifactRecordError,
    manifest_relative_path,
    read_manifest,
    reconcile,
    write_manifest,
)
from .contracts import validate_artifact
from .copy_template import TEMPLATES, create_artifact_from_template, register_artifact
from .inventory import (
    ArtifactRecord,
    InventoryReport,
    artifact_root_for,
    load_inventory,
    source_readiness_error,
)
from .planner import CapabilityRecord
from .jsonio import LockTimeoutError, file_lock, write_json_atomic
from .run_state import load_state as load_run_state, run_scope_error, sha256_file
from .stage_gate import check_state, write_gate_result
from .validate_artifact import validate_artifact_file
from .validate_test_cases import validate_test_case_file
from .workflow_registry import WorkflowRegistryError, load_workflow
from .paths import project_workspace, run_state_file


@dataclass(frozen=True)
class TemplateRecord:
    template_id: str
    artifact_type: str
    path: Path
    validator: str


@dataclass
class TemplateRegistry:
    templates: dict[str, TemplateRecord] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ScaffoldResult:
    manifest_path: Path
    content_path: Path


@dataclass
class GateResult:
    artifact_id: str
    passed: bool
    errors: list[str] = field(default_factory=list)
    marked_ready: bool = False


class ArtifactActionError(AgentNextError):
    """Raised when a local artifact lifecycle action is unsafe or invalid."""


def planned_input_entry(record: ArtifactRecord) -> dict[str, Any]:
    return {
        "id": record.artifact_id,
        "type": record.artifact_type,
        "path": record.metadata["content_path"],
        "producer_phase": "Registered Ready Input",
        "inventory_revision": record.revision,
        "source_artifacts": list(record.metadata["source_artifacts"]),
        "validation": {"status": "passed"},
    }


def attach_artifact_inputs(
    *,
    root: Path,
    run_id: str,
    records: Sequence[ArtifactRecord],
    profile: dict[str, Any] | None = None,
) -> None:
    """Expose ready inventory inputs to one Run State for gates and traceability."""
    try:
        state_path = run_state_file(root.resolve(), run_id, profile=profile)
    except ValueError as exc:
        raise ArtifactActionError(str(exc)) from exc
    if state_path is None:
        raise ArtifactActionError(
            f"run {run_id} does not exist under outputs/<project>/runs"
        )
    for record in records:
        if record.effective_status != "ready":
            raise ArtifactActionError(
                f"run input artifact is not ready: {record.artifact_id}@{record.revision}"
            )
        registered = register_artifact(
            state_path=state_path,
            artifact_id=record.artifact_id,
            artifact_type=record.artifact_type,
            destination=Path(str(record.metadata["content_path"])),
            producer_phase="Registered Ready Input",
            source_artifacts=list(record.metadata["source_artifacts"]),
            validation_status="passed",
        )
        if not registered:
            raise ArtifactActionError(f"run state does not exist: runs/{run_id}/state.json")


ARTIFACT_FILENAMES = {
    artifact_type: f"{template_id}.md"
    for template_id, (_path, artifact_type) in TEMPLATES.items()
}


def load_template_registry(root: Path) -> TemplateRegistry:
    root = root.resolve()
    registry = TemplateRegistry()
    artifact_types: set[str] = set()
    for template_id, (filename, artifact_type) in TEMPLATES.items():
        if template_id in registry.templates:
            registry.errors.append(f"duplicate artifact template id: {template_id}")
            continue
        if artifact_type in artifact_types:
            registry.errors.append(f"duplicate artifact template type: {artifact_type}")
            continue
        path = Path("templates") / filename
        if not (root / path).is_file():
            registry.errors.append(f"artifact template does not exist: {path}")
            continue
        if artifact_type != "test_cases" and artifact_type not in ARTIFACT_SPECS:
            registry.errors.append(f"artifact type has no validator: {artifact_type}")
            continue
        artifact_types.add(artifact_type)
        registry.templates[template_id] = TemplateRecord(
            template_id=template_id,
            artifact_type=artifact_type,
            path=path,
            validator="test_cases" if artifact_type == "test_cases" else "artifact",
        )
    return registry


def _resolve_sources(
    inventory: InventoryReport,
    metadata: dict[str, Any],
    scope_id: str,
    source_references: Sequence[str],
) -> list[Any]:
    """Resolve and check every ``id@revision`` this artifact depends on."""

    records_by_reference = {
        f"{item.artifact_id}@{item.revision}": item for item in inventory.records
    }
    sources = []
    for reference in source_references:
        record = records_by_reference.get(reference)
        if record is None:
            raise ArtifactActionError(f"source artifact is missing or revision changed: {reference}")
        if record.effective_status != "ready":
            raise ArtifactActionError(f"source artifact is not ready: {reference}")
        if not metadata.get("cross_scope_inputs", False) and record.scope_id != scope_id:
            raise ArtifactActionError(
                f"cross-scope source is not allowed: {reference} belongs to {record.scope_id}"
            )
        sources.append(record)
    source_types = {item.artifact_type for item in sources}
    requires = metadata.get("requires", {})
    missing = sorted(set(requires.get("all", [])) - source_types)
    if missing:
        raise ArtifactActionError("missing required source types: " + ", ".join(missing))
    any_types = set(requires.get("any", []))
    if any_types and not (any_types & source_types):
        raise ArtifactActionError(
            "one of these source types is required: " + ", ".join(sorted(any_types))
        )
    return sources


def scaffold_artifact(
    *,
    root: Path,
    profile: dict[str, Any],
    capability: CapabilityRecord,
    scope_id: str,
    artifact_id: str,
    source_references: Sequence[str],
    tracks: Sequence[str],
    run_id: str | None = None,
    revise: bool = False,
) -> ScaffoldResult:
    root = root.resolve()
    metadata = capability.metadata
    if run_id:
        try:
            state_path = run_state_file(root, run_id, profile=profile)
        except ValueError as exc:
            raise ArtifactActionError(str(exc)) from exc
        if state_path is None:
            raise ArtifactActionError(
                f"run {run_id} does not exist under outputs/<project>/runs"
            )
        try:
            state = load_run_state(state_path, run_id)
        except (OSError, ValueError) as exc:
            raise ArtifactActionError(f"invalid run state: {exc}") from exc
        scope_error = run_scope_error(state, scope_id)
        if scope_error:
            raise ArtifactActionError(scope_error)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", artifact_id):
        raise ArtifactActionError("artifact id contains unsafe characters")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", scope_id):
        raise ArtifactActionError("scope id contains unsafe characters")
    if len(set(source_references)) != len(source_references):
        raise ArtifactActionError("source artifact references must be unique")
    if metadata["side_effect"]:
        raise ArtifactActionError("scaffold only supports local, side-effect-free capabilities")
    outputs = metadata["produces"]
    if len(outputs) != 1:
        raise ArtifactActionError("scaffold requires a capability with exactly one output")
    template_id = metadata.get("template")
    if not template_id:
        raise ArtifactActionError(f"capability {capability.capability_id} has no template")
    registry = load_template_registry(root)
    if registry.errors:
        raise ArtifactActionError("invalid template registry: " + "; ".join(registry.errors))
    template = registry.templates.get(template_id)
    if template is None:
        raise ArtifactActionError(f"unknown artifact template: {template_id}")
    artifact_type = outputs[0]
    if template.artifact_type != artifact_type:
        raise ArtifactActionError(
            f"template {template_id} produces {template.artifact_type}, expected {artifact_type}"
        )
    if template_id not in TEMPLATES or TEMPLATES[template_id][1] != artifact_type:
        raise ArtifactActionError(
            f"template {template_id} is not managed by copy_template.py for {artifact_type}"
        )

    declared_tracks = set((profile.get("project") or {}).get("tracks") or ())
    if len(set(tracks)) != len(tracks):
        raise ArtifactActionError("artifact tracks must be unique")
    if declared_tracks and (not tracks or set(tracks) - declared_tracks):
        raise ArtifactActionError("artifact tracks must be declared by the project")
    inventory = load_inventory(root, profile)
    if inventory.errors:
        raise ArtifactActionError("invalid inventory: " + "; ".join(inventory.errors))
    existing_record = next(
        (item for item in inventory.records if item.artifact_id == artifact_id), None
    )
    _resolve_sources(inventory, metadata, scope_id, source_references)
    if run_id:
        planned_inputs = {
            step.get("capability_id"): list(step.get("inputs", []) or [])
            for step in state.get("plan", []) or []
        }
        pinned = planned_inputs.get(capability.capability_id, [])
        missing = [reference for reference in pinned if reference not in source_references]
        if missing:
            raise ArtifactActionError(
                "planned inputs are not in the source references: "
                + ", ".join(missing)
                + f"; pass them or replan with plan --run-id {run_id}"
            )
    if revise:
        if existing_record is None:
            raise ArtifactActionError(f"cannot revise a missing artifact: {artifact_id}")
        if existing_record.metadata.get("status") != "ready":
            raise ArtifactActionError(
                f"cannot revise artifact {artifact_id}: status is "
                f"{existing_record.metadata.get('status', 'unknown')}, "
                "only a published artifact is revised"
            )
        if run_id is None:
            raise ArtifactActionError("revising an artifact needs --run-id and its run entry")
        return _revise_artifact(
            root=root,
            profile=profile,
            record=existing_record,
            run_id=run_id,
            source_references=source_references,
        )
    if existing_record is not None:
        raise ArtifactActionError(
            f"artifact id already exists: {artifact_id}; pass --revise to publish a new revision"
        )

    artifact_root = artifact_root_for(profile)
    try:
        workflow = load_workflow(root, str(metadata["workflow"]))
    except WorkflowRegistryError as exc:
        raise ArtifactActionError(str(exc)) from exc
    scope_directory = workflow.scope_directory
    relative_directory = artifact_root / scope_directory / scope_id
    content_path = relative_directory / ARTIFACT_FILENAMES[artifact_type]
    registry_run_id = run_id or "inventory-only"
    workspace = project_workspace(root, str(profile["project"]["id"]), profile)
    manifest_path = (
        workspace / "runs" / registry_run_id / "artifacts" / f"{artifact_id}.json"
    ).relative_to(root)
    absolute_manifest = root / manifest_path
    absolute_content = root / content_path
    if absolute_manifest.exists() or absolute_content.exists():
        raise ArtifactActionError(f"artifact output already exists for {artifact_id}")
    artifact = {
        "schema_version": 1,
        "id": artifact_id,
        "type": artifact_type,
        "project_id": profile["project"]["id"],
        "scope_id": scope_id,
        "tracks": list(tracks),
        "status": "draft",
        "revision": 1,
        "content_path": content_path.as_posix(),
        "source_artifacts": list(source_references),
        "evidence": [],
        "validation": {"status": "pending", "errors": []},
    }
    if run_id:
        artifact["run_id"] = run_id
    artifact_errors = validate_artifact(artifact)
    if artifact_errors:
        raise ArtifactActionError("generated artifact is invalid: " + "; ".join(artifact_errors))
    created_files: list[Path] = []
    try:
        absolute_manifest.parent.mkdir(parents=True, exist_ok=True)
        create_artifact_from_template(
            root=root,
            run_id=run_id or "inventory-only",
            template=template_id,
            destination=content_path,
            producer_phase=str(metadata["phase"]),
            artifact_id=artifact_id,
            source_artifacts=list(source_references),
            register_state=False,
            artifacts_root=artifact_root,
            profile=profile,
        )
        created_files.append(absolute_content)
        write_json_atomic(absolute_manifest, artifact)
        created_files.append(absolute_manifest)
        if run_id:
            try:
                state_path = run_state_file(root, run_id, profile=profile)
            except ValueError as exc:
                raise ArtifactActionError(str(exc)) from exc
            if state_path is None:
                raise ArtifactActionError(
                    f"run {run_id} does not exist under outputs/<project>/runs"
                )
            registered = register_artifact(
                state_path=state_path,
                artifact_id=artifact_id,
                artifact_type=artifact_type,
                destination=content_path,
                producer_phase=str(metadata["phase"]),
                source_artifacts=list(source_references),
                validation_status="pending",
            )
            if not registered:
                raise OSError(f"run state does not exist: runs/{run_id}/state.json")
    except (OSError, ValueError) as exc:
        for created_file in created_files:
            created_file.unlink(missing_ok=True)
        raise ArtifactActionError(f"cannot scaffold artifact: {exc}") from exc
    return ScaffoldResult(manifest_path=manifest_path, content_path=content_path)


def _revise_artifact(
    *,
    root: Path,
    profile: dict[str, Any],
    record: ArtifactRecord,
    run_id: str,
    source_references: Sequence[str],
) -> ScaffoldResult:
    """Reopen a published artifact for a new revision, keeping its content.

    The manifest loses its publish verdict and content hash so the next
    ``gate --mark-ready`` has to pass again; the content file is left alone
    because the author is about to edit it.
    """

    try:
        manifest = read_manifest(root, profile, run_id, record.artifact_id)
    except ArtifactRecordError as exc:
        raise ArtifactActionError(str(exc)) from exc
    if manifest is None:
        raise ArtifactActionError(f"artifact {record.artifact_id} has no manifest to revise")
    try:
        state_path = run_state_file(root, run_id, profile=profile)
    except ValueError as exc:
        raise ArtifactActionError(str(exc)) from exc
    if state_path is None:
        raise ArtifactActionError(f"run {run_id} does not exist under outputs/<project>/runs")
    try:
        state = load_run_state(state_path, run_id)
    except (OSError, ValueError) as exc:
        raise ArtifactActionError(f"invalid run state: {exc}") from exc
    entry = next(
        (item for item in state.get("artifacts", []) if item.get("id") == record.artifact_id),
        None,
    )
    if entry is None:
        raise ArtifactActionError(
            f"run {run_id} does not register artifact {record.artifact_id}"
        )
    producer_phase = str(entry.get("producer_phase", ""))
    manifest["revision"] = int(manifest.get("revision", 1)) + 1
    manifest["source_artifacts"] = list(source_references)
    manifest["status"] = "draft"
    manifest["validation"] = {"status": "pending", "errors": []}
    manifest.pop("content_sha256", None)
    write_manifest(root, profile, run_id, record.artifact_id, manifest)
    registered = register_artifact(
        state_path=state_path,
        artifact_id=record.artifact_id,
        artifact_type=str(manifest["type"]),
        destination=Path(manifest["content_path"]),
        producer_phase=producer_phase,
        source_artifacts=list(source_references),
        validation_status="pending",
    )
    if not registered:
        raise ArtifactActionError(f"run state does not exist: {state_path}")
    manifest_path = manifest_relative_path(root, profile, run_id, record.artifact_id)
    return ScaffoldResult(
        manifest_path=manifest_path, content_path=Path(manifest["content_path"])
    )


def _publish_artifact(root: Path, record: ArtifactRecord, content_path: Path) -> None:
    """Mark a manifest ready; only an explicit ``gate --mark-ready`` does this."""

    content_hash = sha256_file(content_path)
    published_hash = record.metadata.get("content_sha256")
    if record.metadata["status"] == "ready" and published_hash != content_hash:
        record.metadata["revision"] += 1
    record.metadata["status"] = "ready"
    record.metadata["content_sha256"] = content_hash
    record.metadata["validation"] = {
        "status": "passed",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "errors": [],
    }
    write_json_atomic(root / record.path, record.metadata)


def _gate_registered_artifact(
    *,
    artifact_id: str,
    root: Path,
    profile: dict[str, Any],
    record: ArtifactRecord,
    content_path: Path,
    state_path: Path,
    run_id: str,
    mark_ready: bool,
) -> GateResult:
    """Run the stage gate and record its result, with the run lock held."""

    try:
        state = load_run_state(state_path, run_id)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return GateResult(artifact_id, False, [f"invalid run state: {exc}"])
    try:
        reconcile(state, root=root, profile=profile, run_id=run_id)
    except ArtifactRecordError as exc:
        return GateResult(artifact_id, False, [str(exc)])
    state_artifact = next(
        (
            item
            for item in state.get("artifacts", [])
            if item.get("id") == artifact_id
            and item.get("path") == record.metadata["content_path"]
        ),
        None,
    )
    if state_artifact is None:
        return GateResult(
            artifact_id,
            False,
            [f"run {run_id} does not register artifact {artifact_id}"],
        )
    if mark_ready:
        current_phase = str(state.get("phase", ""))
        producer_phase = str(state_artifact.get("producer_phase", ""))
        if producer_phase != current_phase:
            message = (
                f"artifact {artifact_id} was produced in phase {producer_phase}, "
                f"not the current phase {current_phase}; "
                "pass --revise to publish a new revision"
            )
            # A refused publish is a precondition failure, not a verdict on the
            # phase: leave the recorded gate result alone.
            return GateResult(artifact_id, False, [message])
    stage_errors = check_state(state, strict_phase=True, repo_root=root, profile=profile)
    if stage_errors:
        write_gate_result(state_path, state, stage_errors)
        return GateResult(
            artifact_id,
            False,
            [f"stage gate: {message}" for message in stage_errors],
        )
    if mark_ready:
        _publish_artifact(root, record, content_path)
    write_gate_result(state_path, state, [], promote_artifacts=True, repo_root=root)
    return GateResult(artifact_id, True, marked_ready=mark_ready)


def gate_artifact(
    *,
    root: Path,
    profile: dict[str, Any],
    artifact_id: str,
    mark_ready: bool = False,
    run_id: str | None = None,
) -> GateResult:
    root = root.resolve()
    inventory = load_inventory(root, profile)
    if inventory.errors:
        return GateResult(artifact_id, False, [f"inventory: {item}" for item in inventory.errors])
    record = next((item for item in inventory.records if item.artifact_id == artifact_id), None)
    if record is None:
        return GateResult(artifact_id, False, [f"artifact does not exist: {artifact_id}"])
    records = {item.artifact_id: item for item in inventory.records}
    errors = [
        error for reference in record.metadata["source_artifacts"]
        if (error := source_readiness_error(reference, records))
    ]

    content_path = root / record.metadata["content_path"]
    if not content_path.is_file():
        errors.append(f"artifact content does not exist: {record.metadata['content_path']}")
    elif record.artifact_type == "test_cases":
        errors.extend(
            validate_test_case_file(content_path, source_root=root)
        )
    elif record.artifact_type in ARTIFACT_SPECS:
        errors.extend(
            validate_artifact_file(
                content_path, expected_artifact_type=record.artifact_type
            )
        )
    if errors:
        return GateResult(artifact_id, False, errors)

    artifact_run_id = str(record.metadata.get("run_id", "")).strip()
    if artifact_run_id and artifact_run_id != run_id:
        return GateResult(
            artifact_id,
            False,
            [f"artifact belongs to run {artifact_run_id}, not {run_id}"],
        )
    effective_run_id = run_id or artifact_run_id
    if not effective_run_id:
        if mark_ready:
            _publish_artifact(root, record, content_path)
        return GateResult(artifact_id, True, marked_ready=mark_ready)
    try:
        state_path = run_state_file(root, str(effective_run_id), profile=profile)
    except ValueError as exc:
        return GateResult(artifact_id, False, [str(exc)])
    if state_path is None or not state_path.is_file():
        return GateResult(
            artifact_id,
            False,
            [f"run {effective_run_id} does not exist under outputs/<project>/runs"],
        )
    # The gate mutates the run, so it must hold the same lock as record/plan/gate.
    try:
        with file_lock(state_path):
            return _gate_registered_artifact(
                artifact_id=artifact_id,
                root=root,
                profile=profile,
                record=record,
                content_path=content_path,
                state_path=state_path,
                run_id=str(effective_run_id),
                mark_ready=mark_ready,
            )
    except LockTimeoutError as exc:
        return GateResult(artifact_id, False, [str(exc)])
