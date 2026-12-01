"""Register existing local source documents as inventory artifacts."""

from __future__ import annotations

try:  # imported as ``tools.<module>``
    from .errors import AgentNextError
except ImportError:  # imported as a flat module (scripts, tests)
    from errors import AgentNextError

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .artifact_frontmatter import ARTIFACT_SPECS
from .contracts import validate_artifact
from .inventory import load_inventory
from .jsonio import write_json_atomic
from .run_state import load_state as load_run_state, run_scope_error, sha256_file
from .validate_artifact import validate_artifact_file
from .validate_test_cases import validate_test_case_file
from .paths import project_workspace, run_state_file


@dataclass(frozen=True)
class RegistrationResult:
    manifest_path: Path


class RegistrationError(AgentNextError):
    """Raised when an existing source cannot safely enter the inventory."""


def _content_errors(path: Path, *, artifact_type: str) -> list[str]:
    """Check the content of the types Core knows how to validate.

    Custom types have no registered validator: publishing them is a trusted
    declaration, and the gate cannot re-check them either.
    """
    if artifact_type == "test_cases":
        return validate_test_case_file(path)
    if artifact_type in ARTIFACT_SPECS:
        return validate_artifact_file(path, expected_artifact_type=artifact_type)
    return []


def register_existing_artifact(
    *,
    root: Path,
    profile: dict,
    artifact_id: str,
    artifact_type: str,
    scope_id: str,
    content_path: Path,
    tracks: Sequence[str],
    source_artifacts: Sequence[str] = (),
    ready: bool = False,
    run_id: str | None = None,
    revise: bool = False,
) -> RegistrationResult:
    """Create a run artifact record for an existing repository-local source file."""
    root = root.resolve()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", artifact_id):
        raise RegistrationError("artifact id contains unsafe characters")
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", artifact_type):
        raise RegistrationError("artifact type contains unsafe characters")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", scope_id):
        raise RegistrationError("scope id contains unsafe characters")
    declared_tracks = set((profile.get("project") or {}).get("tracks") or ())
    if len(set(tracks)) != len(tracks):
        raise RegistrationError("artifact tracks must be unique")
    if declared_tracks:
        if not tracks:
            raise RegistrationError("artifact tracks must be non-empty: the project declares tracks")
        unknown_tracks = sorted(set(tracks) - declared_tracks)
        if unknown_tracks:
            raise RegistrationError("unknown project tracks: " + ", ".join(unknown_tracks))
    if len(set(source_artifacts)) != len(source_artifacts):
        raise RegistrationError("source artifact references must be unique")

    absolute_content = content_path if content_path.is_absolute() else root / content_path
    absolute_content = absolute_content.resolve()
    if not absolute_content.is_file():
        raise RegistrationError(f"content file does not exist: {content_path}")
    try:
        logical_content = absolute_content.relative_to(root).as_posix()
    except ValueError as exc:
        raise RegistrationError("content file must be inside the repository root") from exc

    if ready:
        content_errors = _content_errors(absolute_content, artifact_type=artifact_type)
        if content_errors:
            raise RegistrationError(
                "content is not ready; register as draft or fix it first: "
                + "; ".join(content_errors)
            )

    inventory = load_inventory(root, profile)
    if inventory.errors:
        raise RegistrationError("invalid inventory: " + "; ".join(inventory.errors))
    existing = next(
        (record for record in inventory.records if record.artifact_id == artifact_id),
        None,
    )
    if existing is not None and not revise:
        raise RegistrationError(
            f"artifact id already exists: {artifact_id}; "
            "pass --revise to publish a new revision"
        )

    registry_run_id = run_id or f"import-{profile['project']['id']}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", registry_run_id):
        raise RegistrationError("run id contains unsafe characters")
    try:
        state_path = run_state_file(root, registry_run_id)
    except ValueError as exc:
        raise RegistrationError(str(exc)) from exc
    if state_path is not None and state_path.is_file():
        try:
            state = load_run_state(state_path, registry_run_id)
        except (OSError, ValueError) as exc:
            raise RegistrationError(f"invalid run state: {exc}") from exc
        if state.get("project_id") and state["project_id"] != profile["project"]["id"]:
            raise RegistrationError(f"run {registry_run_id} belongs to project {state['project_id']}")
        scope_error = run_scope_error(state, scope_id)
        if scope_error:
            raise RegistrationError(scope_error)
    workspace = project_workspace(root, str(profile["project"]["id"]), profile)
    manifest_path = (
        workspace / "runs" / registry_run_id / "artifacts" / f"{artifact_id}.json"
    ).relative_to(root)
    absolute_manifest = root / manifest_path
    if existing is not None:
        absolute_manifest = root / existing.path
    elif absolute_manifest.exists():
        raise RegistrationError(f"artifact record already exists: {manifest_path}")

    status = "ready" if ready else "draft"
    validation_status = "passed" if ready else "pending"
    artifact = {
        "schema_version": 1,
        "id": artifact_id,
        "type": artifact_type,
        "project_id": profile["project"]["id"],
        "scope_id": scope_id,
        "tracks": list(tracks),
        "status": status,
        "revision": int(existing.metadata.get("revision", 1)) + 1 if existing else 1,
        "content_path": logical_content,
        "content_sha256": sha256_file(absolute_content),
        "source_artifacts": list(source_artifacts),
        "evidence": [{"type": "document", "reference": logical_content}],
        "validation": {"status": validation_status},
    }
    errors = validate_artifact(artifact)
    if errors:
        raise RegistrationError("generated metadata is invalid: " + "; ".join(errors))
    absolute_manifest.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(absolute_manifest, artifact)
    return RegistrationResult(manifest_path=manifest_path)
