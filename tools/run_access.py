#!/usr/bin/env python3
"""Locate a run, check who owns it, and write it under one lock."""

from __future__ import annotations

try:  # imported as ``tools.<module>``
    from .errors import AgentNextError
except ImportError:  # imported as a flat module (scripts, tests)
    from errors import AgentNextError

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

if __package__ in {None, ""}:
    from artifact_record import ArtifactRecordError, reconcile
    from contracts import validate_schema  # noqa: E402
    from jsonio import file_lock, write_json_atomic  # noqa: E402
    from paths import (  # noqa: E402
        configured_project_profiles, require_safe_run_id, resolve_run_dir, workspace_relative,
    )
    from run_state import (  # noqa: E402
        add_repositories,
        load_state as load_run_state,
        normalize_knowledge_plan_status,
        parse_knowledge_used,
        parse_kv_record,
        parse_repository_evidence,
        unique,
        upsert_by_id,
    )
else:
    from .artifact_record import ArtifactRecordError, reconcile
    from .contracts import validate_schema
    from .jsonio import file_lock, write_json_atomic
    from .paths import configured_project_profiles, require_safe_run_id, resolve_run_dir, workspace_relative
    from .run_state import (
        add_repositories,
        load_state as load_run_state,
        normalize_knowledge_plan_status,
        parse_knowledge_used,
        parse_kv_record,
        parse_repository_evidence,
        unique,
        upsert_by_id,
    )


class RunAccessError(AgentNextError):
    """The run does not exist, is invalid, or belongs to another project."""


def run_state_path(root: Path, run_id: str, *, profile: dict[str, Any] | None = None) -> Path:
    """Locate an existing ``outputs/<project>/runs/<run-id>/state.json``."""

    root = root.resolve()
    try:
        require_safe_run_id(run_id)
        run_dir = resolve_run_dir(root, run_id, profile=profile)
    except ValueError as exc:
        raise RunAccessError(str(exc)) from exc
    path = run_dir / "state.json" if run_dir is not None else None
    if path is None or not path.is_file():
        raise RunAccessError(
            f"run {run_id} does not exist under {root}/outputs/<project>/runs"
        )
    return path


def check_run_project(
    state: dict[str, Any], profile: dict[str, Any] | None, *, run_id: str = ""
) -> None:
    """Reject a run that belongs to a different Project Profile."""

    if not profile:
        return
    expected = str(profile.get("project", {}).get("id", "")).strip()
    if not expected:
        return
    actual = str(state.get("project_id", "")).strip()
    if actual != expected:
        shown = run_id or str(state.get("run_id", "?"))
        raise RunAccessError(
            f"run {shown} belongs to project {actual or '(unset)'}, not {expected}"
        )


def load_run_for(
    root: Path, run_id: str, *, profile: dict[str, Any] | None = None
) -> tuple[Path, dict[str, Any]]:
    """Load one run and, when a profile is given, prove it belongs to it."""

    path = run_state_path(root, run_id, profile=profile)
    try:
        state = load_run_state(path, run_id)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise RunAccessError(f"invalid run state: {exc}") from exc
    check_run_project(state, profile, run_id=run_id)
    return path, state


def profile_for_run(root: Path, path: Path, state: dict[str, Any]) -> dict[str, Any] | None:
    """Recover the workspace for an existing run when no profile was supplied."""

    project_id = state.get("project_id")
    if not project_id:
        return None
    workspace = path.parent.parent.parent.relative_to(root.resolve())
    for profile in configured_project_profiles(root):
        if (
            profile["project"]["id"] == project_id
            and workspace_relative(project_id, profile) == workspace
        ):
            return profile
    profile = {
        "project": {"id": project_id, "tracks": state.get("tracks", [])},
        "artifacts": {"root": workspace.as_posix()},
    }
    knowledge_root = workspace / "knowledge"
    if (root / knowledge_root).is_dir():
        profile["knowledge"] = {"root": knowledge_root.as_posix()}
    return profile


@contextmanager
def update_run(
    root: Path,
    run_id: str,
    *,
    profile: dict[str, Any] | None = None,
    validate: bool = True,
) -> Iterator[dict[str, Any]]:
    """Read, mutate, validate, and write one run while holding its lock.

    A block that raises leaves the file untouched; the caller's next attempt
    starts from the state on disk.
    """

    path = run_state_path(root, run_id, profile=profile)
    with file_lock(path):
        try:
            state = load_run_state(path, run_id)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise RunAccessError(f"invalid run state: {exc}") from exc
        check_run_project(state, profile, run_id=run_id)
        if state.get("project_id"):
            # Repair the projection from the manifest before anyone adds to it,
            # so a run written by an older tool cannot disagree with itself.
            try:
                reconcile(
                    state, root=root, profile=profile or profile_for_run(root, path, state),
                    run_id=run_id,
                )
            except ArtifactRecordError as exc:
                raise RunAccessError(str(exc)) from exc
        yield state
        if validate:
            errors = validate_schema(state, "run-state")
            if errors:
                raise RunAccessError(
                    "invalid run state update: " + "; ".join(errors)
                )
        write_json_atomic(path, state)


def _append_unique(
    current: Sequence[dict[str, Any]], items: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    result = list(current)
    for item in items:
        if item not in result:
            result.append(item)
    return result


def apply_evidence(
    state: dict[str, Any],
    *,
    knowledge_used: Sequence[str] = (),
    knowledge_plan_status: str | None = None,
    knowledge_plan_summary: str | None = None,
    knowledge_plan_evidence: Sequence[str] = (),
    notes: Sequence[str] = (),
    repositories: Sequence[str] = (),
    repository_evidence: Sequence[str] = (),
    required_environment: Sequence[str] = (),
    checked_environment: Sequence[str] = (),
    environment_target: str | None = None,
    confirmations: Sequence[str] = (),
    traceability: Sequence[str] = (),
) -> list[str]:
    """Apply one ``record`` invocation to a run state in place.

    Every list field is idempotent: recording the same evidence twice leaves
    one entry, so a retried command cannot inflate the state. Returns the
    detail parts for the ``evidence_recorded`` event.
    """

    if repositories:
        add_repositories(state, list(repositories))
    if repository_evidence:
        state["repository_evidence"] = _append_unique(
            state.get("repository_evidence", []),
            [parse_repository_evidence(value) for value in repository_evidence],
        )
    environment = state.setdefault(
        "environment", {"required_groups": [], "checked_groups": [], "target": ""}
    )
    if required_environment:
        environment["required_groups"] = unique(
            [*environment.get("required_groups", []), *required_environment]
        )
    if checked_environment:
        environment["checked_groups"] = unique(
            [*environment.get("checked_groups", []), *checked_environment]
        )
    if environment_target is not None:
        environment["target"] = environment_target
    if confirmations:
        state["confirmations"] = upsert_by_id(
            state.get("confirmations", []),
            [
                parse_kv_record(value, required=["id", "action", "status"])
                for value in confirmations
            ],
        )
    if traceability:
        state["traceability"] = _append_unique(
            state.get("traceability", []),
            [
                parse_kv_record(value, required=["from", "to", "relation"])
                for value in traceability
            ],
        )
    if knowledge_used:
        state["knowledge_used"] = _append_unique(
            state.get("knowledge_used", []),
            [parse_knowledge_used(value) for value in knowledge_used],
        )
    plan = state.get("knowledge_plan")
    if knowledge_plan_status:
        try:
            status = normalize_knowledge_plan_status(knowledge_plan_status)
        except ValueError as exc:
            raise RunAccessError(str(exc)) from exc
        plan = state.setdefault(
            "knowledge_plan", {"status": "pending", "summary": "", "evidence": []}
        )
        plan["status"] = status
    if knowledge_plan_summary is not None:
        plan = state.setdefault(
            "knowledge_plan", {"status": "pending", "summary": "", "evidence": []}
        )
        plan["summary"] = knowledge_plan_summary
    if knowledge_plan_evidence:
        plan = state.setdefault(
            "knowledge_plan", {"status": "pending", "summary": "", "evidence": []}
        )
        plan["evidence"] = unique([*plan.get("evidence", []), *knowledge_plan_evidence])
    if notes:
        state["notes"] = unique([*state.get("notes", []), *notes])
    return [
        f"knowledge_used +{len(knowledge_used)}" if knowledge_used else "",
        f"repositories +{len(repositories)}" if repositories else "",
        f"repository_evidence +{len(repository_evidence)}" if repository_evidence else "",
        f"confirmations +{len(confirmations)}" if confirmations else "",
        f"traceability +{len(traceability)}" if traceability else "",
        f"knowledge_plan_evidence +{len(knowledge_plan_evidence)}"
        if knowledge_plan_evidence
        else "",
        f"notes +{len(notes)}" if notes else "",
    ]
