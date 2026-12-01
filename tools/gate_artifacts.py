#!/usr/bin/env python3
"""Artifact-level checks: manifests, template validation, and case validation."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from artifact_frontmatter import ARTIFACT_SPECS  # noqa: E402
    from gate_common import _managed_roots, has_note  # noqa: E402
    from paths import AGENT_NEXT_ROOT, resolve_managed_repo_path, resolve_run_dir  # noqa: E402
    from validate_artifact import validate_artifact_file  # noqa: E402
    from validate_test_cases import (  # noqa: E402
        CASE_RULES_PATH,
        COVERAGE_REVIEW_RULES_PATH,
        TEST_CASE_DESIGN_RULES_PATH,
        validate_test_case_file,
    )
    from tools.inventory import load_project_inventory, source_readiness_error  # noqa: E402
else:
    from .artifact_frontmatter import ARTIFACT_SPECS
    from .gate_common import _managed_roots, has_note
    from .inventory import load_project_inventory, source_readiness_error
    from .paths import AGENT_NEXT_ROOT, resolve_managed_repo_path, resolve_run_dir
    from .validate_artifact import validate_artifact_file
    from .validate_test_cases import (
        CASE_RULES_PATH,
        COVERAGE_REVIEW_RULES_PATH,
        TEST_CASE_DESIGN_RULES_PATH,
        validate_test_case_file,
    )


def artifact_manifest_path(
    repo_root: Path, run_id: str, artifact_id: str, *, profile: dict[str, Any] | None = None
) -> Path:
    """Locate the artifact manifest that owns the detailed validation record."""
    run_dir = resolve_run_dir(repo_root, run_id, profile=profile)
    if run_dir is None:
        # Unit tests and a state file addressed as ``<root>/runs/<id>`` still
        # keep the manifest beside that file. Project commands do not search
        # this directory.
        run_dir = repo_root / "runs" / run_id
    return run_dir / "artifacts" / f"{artifact_id}.json"


def check_artifact_validation_records(
    state: dict[str, Any],
    *,
    repo_root: Path | None = None,
    profile: dict[str, Any] | None = None,
) -> list[str]:
    """Keep the Run State copy of ``validation`` honest against its manifest.

    ``artifact scaffold`` / ``artifact gate`` write the manifest, which owns the
    detailed record (``checked_at``, ``errors``, content hash). The Run State
    copy is a projection. When the two disagree, one of them is stale, so say so
    instead of silently trusting either side.
    """
    if repo_root is None:
        return []
    run_id = str(state.get("run_id", "")).strip()
    if not run_id:
        return []
    errors: list[str] = []
    reused = [item for item in state.get("artifacts", []) if "inventory_revision" in item]
    source_references: list[tuple[str, str]] = []
    for artifact in state.get("artifacts", []):
        artifact_id = str(artifact.get("id", "")).strip()
        if not artifact_id:
            continue
        manifest = artifact_manifest_path(repo_root, run_id, artifact_id, profile=profile)
        if not manifest.is_file():
            continue
        try:
            record = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"artifact {artifact_id} manifest is unreadable: {exc}")
            continue
        if not isinstance(record, dict):
            errors.append(f"artifact {artifact_id} manifest is not an object")
            continue
        manifest_status = str(record.get("validation", {}).get("status", ""))
        state_status = str(artifact.get("validation", {}).get("status", ""))
        if manifest_status and state_status and manifest_status != state_status:
            errors.append(
                f"artifact {artifact_id} validation is out of sync: "
                f"state={state_status}, manifest={manifest_status}"
            )
        if str(record.get("status", "")) == "ready" and manifest_status != "passed":
            errors.append(
                f"artifact {artifact_id} manifest is ready but its validation "
                f"is {manifest_status or 'missing'}"
            )
        source_references.extend(
            (artifact_id, reference) for reference in record.get("source_artifacts", []) or []
            if isinstance(reference, str) and "@" in reference
        )
    if source_references or reused:
        inventory = load_project_inventory(
            repo_root,
            str(state.get("project_id", "")),
            Path(_managed_roots(profile)[0]),
        )
        errors.extend(f"inventory: {error}" for error in inventory.errors)
        records = {item.artifact_id: item for item in inventory.records}
        for artifact_id, reference in source_references:
            error = source_readiness_error(reference, records)
            if error:
                errors.append(f"artifact {artifact_id}: {error}")
        ready = {
            (item.artifact_id, item.revision, item.artifact_type, item.metadata["content_path"])
            for item in inventory.records
            if item.effective_status == "ready" and item.scope_id == state.get("plan_scope")
        }
        for item in reused:
            key = (item.get("id"), item["inventory_revision"], item.get("type"), item.get("path"))
            if key not in ready:
                errors.append(f"reused artifact {key[0]}@{key[1]} is no longer ready; replan")
    return errors


def check_templated_artifacts(
    state: dict[str, Any],
    *,
    repo_root: Path | None = None,
    profile: dict[str, Any] | None = None,
) -> list[str]:
    errors: list[str] = []
    root = (repo_root or AGENT_NEXT_ROOT).resolve()
    artifact_dir = _managed_roots(profile)[0]
    for artifact in state.get("artifacts", []):
        artifact_type = str(artifact.get("type", "")).strip()
        if artifact_type == "test_cases":
            continue
        if artifact_type not in ARTIFACT_SPECS:
            continue

        artifact_id = artifact.get("id", "<unknown>")
        recorded_path = str(artifact.get("path", "")).strip()
        try:
            path = resolve_managed_repo_path(recorded_path, artifact_dir, root=root)
        except ValueError as error:
            errors.append(
                f"artifact {artifact_id} path must resolve under "
                f"{artifact_dir}/: {recorded_path} ({error})"
            )
            continue
        file_errors = validate_artifact_file(path, expected_artifact_type=artifact_type)
        for message in file_errors:
            errors.append(f"artifact {artifact_id} template validation: {message}")
    return errors


def check_test_case_artifacts(
    state: dict[str, Any],
    *,
    repo_root: Path | None = None,
    profile: dict[str, Any] | None = None,
) -> list[str]:
    errors: list[str] = []
    root = (repo_root or AGENT_NEXT_ROOT).resolve()
    artifact_dir = _managed_roots(profile)[0]
    has_test_cases = False
    knowledge_paths = {
        str(item.get("path", "")).strip()
        for item in state.get("knowledge_used", [])
        if isinstance(item, dict)
    }

    for artifact in state.get("artifacts", []):
        if artifact.get("type") != "test_cases":
            continue
        has_test_cases = True
        artifact_id = artifact.get("id", "<unknown>")
        recorded_path = str(artifact.get("path", "")).strip()
        try:
            path = resolve_managed_repo_path(recorded_path, artifact_dir, root=root)
        except ValueError as error:
            errors.append(
                f"artifact {artifact_id} path must resolve under "
                f"{artifact_dir}/: {recorded_path} ({error})"
            )
            continue
        file_errors = validate_test_case_file(path)
        for message in file_errors:
            errors.append(f"artifact {artifact_id} test case validation: {message}")

    if has_test_cases:
        required_case_references = (
            (
                TEST_CASE_DESIGN_RULES_PATH,
                "case_design_receipt:",
                "test-case-design-methodology.md",
            ),
            (
                COVERAGE_REVIEW_RULES_PATH,
                "coverage_review_receipt:",
                "coverage-review-rules.md",
            ),
            (
                CASE_RULES_PATH,
                "case_rules_receipt:",
                "case-writing-rules.md",
            ),
        )
        for path, note_prefix, filename in required_case_references:
            if path not in knowledge_paths and not has_note(state, note_prefix):
                errors.append(
                    f"test_cases artifact requires knowledge_used path {path} "
                    f"or {note_prefix} note after reading {filename}"
                )
    return errors

