#!/usr/bin/env python3
"""One reader and writer for artifact manifests, and their state projection.

A run carries two views of every artifact: the manifest under
``runs/<run-id>/artifacts/<id>.json`` and the entry in the run state. The
manifest is authoritative -- it is what the inventory and the validators read.
The state entry is a projection so that the gate can answer "is this run's
publishable evidence complete" without opening every file.

Writing both from the same place is what keeps them equal. Rebuilding the
projection from the manifest is what repairs a run written by an older tool.
"""

from __future__ import annotations

try:  # imported as ``tools.<module>``
    from .errors import AgentNextError
except ImportError:  # imported as a flat module (scripts, tests)
    from errors import AgentNextError

import json
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    from jsonio import write_json_atomic
    from paths import project_workspace
else:
    from .jsonio import write_json_atomic
    from .paths import project_workspace


class ArtifactRecordError(AgentNextError):
    """A manifest is missing, unreadable, or does not describe the artifact."""


def manifest_relative_path(
    root: Path, profile: dict | None, run_id: str, artifact_id: str
) -> Path:
    """Repository-relative path of the manifest for one artifact."""

    workspace = project_workspace(
        root.resolve(), str((profile or {}).get("project", {}).get("id", "")), profile
    )
    return (workspace / "runs" / run_id / "artifacts" / f"{artifact_id}.json").relative_to(
        root.resolve()
    )


def read_manifest(
    root: Path, profile: dict | None, run_id: str, artifact_id: str
) -> dict | None:
    """The manifest, or ``None`` when this run never wrote one."""

    path = root.resolve() / manifest_relative_path(root, profile, run_id, artifact_id)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ArtifactRecordError(f"artifact manifest is unreadable: {path}: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("id") != artifact_id:
        raise ArtifactRecordError(
            f"artifact manifest {path} does not describe artifact {artifact_id}"
        )
    return payload


def write_manifest(
    root: Path,
    profile: dict | None,
    run_id: str,
    artifact_id: str,
    payload: dict[str, Any],
) -> Path:
    """Write one manifest atomically and return its absolute path."""

    path = root.resolve() / manifest_relative_path(root, profile, run_id, artifact_id)
    write_json_atomic(path, payload)
    return path


def project_manifest(state: dict[str, Any], artifact_id: str, manifest: dict[str, Any]) -> bool:
    """Copy the manifest's publishable facts into the artifact's state entry.

    Returns True when the entry changed. The producer phase is not part of the
    manifest, so it is never touched here.
    """

    entry = next(
        (item for item in state.get("artifacts", []) if item.get("id") == artifact_id),
        None,
    )
    if entry is None:
        return False
    content_path = manifest.get("content_path")
    evidence = list(manifest.get("source_artifacts", []))
    validation = {"status": (manifest.get("validation") or {}).get("status", "pending")}
    changed = False
    if content_path and entry.get("path") != content_path:
        entry["path"] = content_path
        changed = True
    if entry.get("source_artifacts") != evidence:
        entry["source_artifacts"] = evidence
        changed = True
    if entry.get("validation") != validation:
        entry["validation"] = validation
        changed = True
    return changed


def reconcile(
    state: dict[str, Any],
    *,
    root: Path,
    profile: dict | None,
    run_id: str,
) -> list[str]:
    """Rebuild every artifact projection from its manifest.

    A missing manifest is left alone: runs from before manifests existed keep
    their state entry, and inventing a manifest would guess the producer phase.
    """

    repaired: list[str] = []
    for entry in state.get("artifacts", []):
        artifact_id = str(entry.get("id", ""))
        if not artifact_id:
            continue
        manifest = read_manifest(root, profile, run_id, artifact_id)
        if manifest is None:
            continue
        if project_manifest(state, artifact_id, manifest):
            repaired.append(artifact_id)
    return repaired
