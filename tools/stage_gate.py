#!/usr/bin/env python3
"""Run stage-gate checks for an agent-next state file.

Machine-enforced rules mirror `workflows/stage-gates.md`. Optional phases may
pass with a skip note: `optional_skip:<phase>: <reason>` in `notes[]`.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from artifact_frontmatter import ARTIFACT_SPECS  # noqa: E402
    from gate_artifacts import (  # noqa: E402
        check_artifact_validation_records,
        check_test_case_artifacts,
        check_templated_artifacts,
    )
    from gate_common import _managed_roots, has_note, sha256_file  # noqa: E402
    from jsonio import LockTimeoutError, file_lock, write_json_atomic  # noqa: E402
    from paths import (  # noqa: E402
        AGENT_NEXT_ROOT,
        require_safe_run_id,
        resolve_managed_repo_path,
        resolve_repo_path,
        resolve_run_dir,
    )
    from phases import (  # noqa: E402
        CANONICAL_PHASES,  # compatibility export for direct stage_gate consumers
        normalize_phase,
        phase_validation_error,
        workflow_readme_path,
    )
    from run_state import append_event  # noqa: E402
    from run_state_schema import CURRENT_SCHEMA_VERSION  # noqa: E402
    from tools.inventory import load_project_inventory  # noqa: E402
    from traceability_lint import lint_run_state_traceability  # noqa: E402
    from validate_artifact import validate_artifact_file  # noqa: E402
    from validate_test_cases import (  # noqa: E402
        CASE_RULES_PATH,
        COVERAGE_REVIEW_RULES_PATH,
        TEST_CASE_DESIGN_RULES_PATH,
        validate_test_case_file,
    )
    from workflow_registry import (  # noqa: E402
        WorkflowRegistryError,
        load_workflow,
        load_workflows,
    )
else:
    from .artifact_frontmatter import ARTIFACT_SPECS
    from .gate_artifacts import (
        check_artifact_validation_records,
        check_test_case_artifacts,
        check_templated_artifacts,
    )
    from .gate_common import _managed_roots, has_note, sha256_file
    from .inventory import load_project_inventory
    from .jsonio import LockTimeoutError, file_lock, write_json_atomic
    from .paths import (
        AGENT_NEXT_ROOT,
        require_safe_run_id,
        resolve_managed_repo_path,
        resolve_repo_path,
        resolve_run_dir,
    )
    from .phases import (
        CANONICAL_PHASES,  # compatibility export for direct stage_gate consumers
        normalize_phase,
        phase_validation_error,
        workflow_readme_path,
    )
    from .run_state import append_event
    from .run_state_schema import CURRENT_SCHEMA_VERSION
    from .traceability_lint import lint_run_state_traceability
    from .validate_artifact import validate_artifact_file
    from .validate_test_cases import (
        CASE_RULES_PATH,
        COVERAGE_REVIEW_RULES_PATH,
        TEST_CASE_DESIGN_RULES_PATH,
        validate_test_case_file,
    )
    from .workflow_registry import WorkflowRegistryError, load_workflow, load_workflows


ROUTER_SKILL = "agent-next"


RESOLVED_KNOWLEDGE_PLAN_STATUSES = {"not_needed", "proposed", "confirmed", "rejected"}
VALID_KNOWLEDGE_PLAN_STATUSES = {"pending"} | RESOLVED_KNOWLEDGE_PLAN_STATUSES

REQUIRED_TOP_LEVEL = [
    "schema_version",
    "run_id",
    "entry",
    "workflow",
    "phase",
    "required_skills",
    "loaded_skills",
    "skill_receipts",
    "repositories",
    "repository_evidence",
    "knowledge_used",
    "knowledge_plan",
    "environment",
    "confirmations",
    "artifacts",
    "traceability",
    "gate_results",
]

ARTIFACT_REQUIRED = [
    "id",
    "type",
    "path",
    "producer_phase",
    "source_artifacts",
    "validation",
]

# Keys per phase rule:
# - required_skills: skills that must be declared and loaded (router added automatically)
# - required_skills_any: at least one of these skills must be declared and loaded
# - artifact_types: required artifact types for the phase
# - optional_artifact_types: acceptable artifacts when an optional phase is performed
# - optional: phase may be skipped with optional_skip:<phase>: note
# - knowledge: requires knowledge_used or knowledge_not_applicable: note
# - repository_evidence: requires repository_evidence or repository_not_applicable: note
# - knowledge_plan_resolved: knowledge_plan.status must not remain pending
# - require_intake_input: requires intake_input: note (feature testing)
# - require_bug_intake: requires bug_intake: note (bug regression)
# - require_environment_target: environment.target must be non-empty
# - require_note_prefixes: at least one note must start with each prefix
# - traceability: traceability list must not be empty
def load_phase_rules(root: Path | None = None) -> dict[tuple[str, str], dict[str, Any]]:
    registry = load_workflows(root or AGENT_NEXT_ROOT)
    if registry.errors:
        raise WorkflowRegistryError(
            "invalid workflow registry: " + "; ".join(registry.errors)
        )
    return {
        (workflow_id, phase.name): dict(phase.gate)
        for workflow_id, workflow in registry.records.items()
        for phase in workflow.phases
    }


def load_state(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)




def has_optional_skip(state: dict[str, Any], phase: str) -> bool:
    phase_prefix = f"optional_skip:{phase}:"
    return any(str(note).startswith(phase_prefix) for note in state.get("notes", []))


def artifact_types(state: dict[str, Any]) -> set[str]:
    return {artifact.get("type") for artifact in state.get("artifacts", []) if artifact.get("type")}


def release_scope_tracks(state: dict[str, Any]) -> set[str]:
    tracks = state.get("release_scope_tracks", [])
    if not isinstance(tracks, list):
        return set()
    return {str(track) for track in tracks}




def valid_receipt_skills(
    state: dict[str, Any], phase: str, *, repo_root: Path | None = None
) -> set[str]:
    root = (repo_root or AGENT_NEXT_ROOT).resolve()
    valid: set[str] = set()
    for receipt in state.get("skill_receipts", []):
        raw_path = str(receipt.get("path", "")).strip()
        expected_sha = str(receipt.get("sha256", "")).strip()
        if not raw_path or Path(raw_path).is_absolute() or receipt.get("supports_phase") != phase:
            continue
        path = resolve_repo_path(raw_path, root=root)
        try:
            in_skills = path.resolve().is_relative_to((root / "skills").resolve())
        except OSError:
            in_skills = False
        if not in_skills or not path.is_file() or len(expected_sha) != 64:
            continue
        if sha256_file(path) == expected_sha:
            valid.add(str(receipt.get("skill", "")))
    return valid


def check_recorded_reference_paths(
    state: dict[str, Any],
    *,
    repo_root: Path | None = None,
    profile: dict[str, Any] | None = None,
) -> list[str]:
    errors: list[str] = []
    root = (repo_root or AGENT_NEXT_ROOT).resolve()
    knowledge_root = (root / _managed_roots(profile)[1]).resolve()
    skills_root = (root / "skills").resolve()
    for item in state.get("knowledge_used", []):
        if not isinstance(item, dict):
            continue
        raw_path = str(item.get("path", "")).strip()
        if not raw_path:
            continue
        if Path(raw_path).is_absolute():
            errors.append(f"knowledge_used path must be repo-relative: {raw_path}")
            continue
        path = resolve_repo_path(raw_path, root=root)
        try:
            resolved = path.resolve()
            allowed = resolved.is_relative_to(knowledge_root) or (
                resolved.is_relative_to(skills_root)
                and "/references/" in raw_path.replace("\\", "/")
            )
        except OSError:
            allowed = False
        if not allowed:
            errors.append(
                "knowledge_used path must be under knowledge/ or a skills/*/references/ directory: "
                f"{raw_path}"
            )
        elif not path.is_file():
            errors.append(f"knowledge_used path does not exist: {raw_path}")
    return errors


def check_predecessor_gate(
    state: dict[str, Any], entry: str, phase: str, *, repo_root: Path | None = None
) -> list[str]:
    root = repo_root or AGENT_NEXT_ROOT
    try:
        record = load_workflow(root, entry)
        phases = tuple(item.name for item in record.phases)
    except WorkflowRegistryError:
        phases = None
    if not phases or phase not in phases:
        return []
    index = phases.index(phase)
    if index == 0:
        return []
    predecessor = phases[index - 1]
    passed = any(
        result.get("phase") == predecessor and result.get("status") == "passed"
        for result in state.get("gate_results", [])
        if isinstance(result, dict)
    )
    if passed:
        return []
    return [f"phase {phase} requires predecessor gate passed: {predecessor}"]


def repository_records(state: dict[str, Any]) -> list[dict[str, Any]]:
    repositories = state.get("repositories", {})
    records: list[dict[str, Any]] = []
    for kind in ("dev", "test", "tools"):
        for item in repositories.get(kind, []):
            if isinstance(item, dict):
                records.append(item)
    return records


def check_repository_evidence_records(state: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    records_by_name = {
        str(record.get("name", "")): record
        for record in repository_records(state)
        if record.get("name")
    }
    for evidence in state.get("repository_evidence", []):
        if not isinstance(evidence, dict):
            continue
        repo = str(evidence.get("repo", "")).strip()
        if not repo:
            continue
        record = records_by_name.get(repo)
        if record is None:
            errors.append(f"repository_evidence repo has no matching repository record: {repo}")
            continue
        if not any(
            record.get(field)
            for field in ("branch", "tag", "commit", "working_tree_state")
        ):
            errors.append(
                f"repository record {repo} requires branch, tag, commit, or working_tree_state"
            )
    return errors










def _check_identity(state: dict[str, Any], root: Path, errors: list[str]) -> None:
    for field in REQUIRED_TOP_LEVEL:
        if field not in state:
            errors.append(f"missing top-level field: {field}")

    for field in ("run_id", "entry", "workflow", "phase"):
        if not state.get(field):
            errors.append(f"empty required field: {field}")

    if state.get("schema_version") != CURRENT_SCHEMA_VERSION:
        errors.append(f"schema_version must be {CURRENT_SCHEMA_VERSION}")

    project_id = str(state.get("project_id", "")).strip()
    tracks = state.get("tracks", [])
    if not project_id:
        errors.append("run identity requires project_id")
    elif not isinstance(tracks, list) or any(
        not isinstance(track, str) or not track for track in tracks
    ):
        errors.append("run identity requires tracks to be a list of names")

    phase_error = phase_validation_error(state.get("entry"), str(state.get("phase", "")), root=root)
    if phase_error:
        errors.append(f"phase {phase_error}")

    entry = state.get("entry")
    try:
        expected_workflow = workflow_readme_path(entry, root=root)
    except (KeyError, ValueError):
        expected_workflow = None
    if expected_workflow and state.get("workflow") != expected_workflow:
        errors.append(
            f"workflow must match entry {entry}: expected {expected_workflow}, "
            f"got {state.get('workflow')!r}"
        )


def _check_receipt_records(
    state: dict[str, Any],
    *,
    required_skills: set[str],
    current_phase: str,
    verify_live_evidence: bool,
    repo_root: Path | None,
    errors: list[str],
) -> None:
    for receipt in state.get("skill_receipts", []):
        skill = receipt.get("skill", "<unknown>")
        for field in ("skill", "path", "sha256", "supports_phase"):
            if not receipt.get(field):
                errors.append(f"skill receipt {skill} missing field: {field}")
        sha256 = receipt.get("sha256", "")
        if sha256 and len(sha256) != 64:
            errors.append(f"skill receipt {skill} has invalid sha256")
        if not verify_live_evidence:
            continue
        raw_path = str(receipt.get("path", "")).strip()
        if raw_path and Path(raw_path).is_absolute():
            errors.append(f"skill receipt {skill} path must be repo-relative")
        elif raw_path:
            root = (repo_root or AGENT_NEXT_ROOT).resolve()
            path = resolve_repo_path(raw_path, root=root)
            try:
                in_skills = path.resolve().is_relative_to((root / "skills").resolve())
            except OSError:
                in_skills = False
            if not in_skills:
                errors.append(f"skill receipt {skill} path must be under skills/: {raw_path}")
            elif not path.is_file():
                errors.append(f"skill receipt {skill} path does not exist: {raw_path}")
            elif (
                skill in required_skills
                and receipt.get("supports_phase") == current_phase
                and len(sha256) == 64
                and sha256_file(path) != sha256
            ):
                errors.append(f"skill receipt {skill} sha256 does not match current file: {raw_path}")


def _check_skills(
    state: dict[str, Any],
    *,
    current_phase: str,
    verify_live_evidence: bool,
    repo_root: Path | None,
    errors: list[str],
) -> None:
    required_skills = set(state.get("required_skills", []))
    loaded_skills = set(state.get("loaded_skills", []))
    if ROUTER_SKILL not in required_skills:
        errors.append(f"required_skills must include router skill: {ROUTER_SKILL}")
    if ROUTER_SKILL not in loaded_skills:
        errors.append(f"loaded_skills must include router skill: {ROUTER_SKILL}")

    missing_skills = sorted(required_skills - loaded_skills)
    if missing_skills:
        errors.append(f"required skills not loaded: {', '.join(missing_skills)}")

    receipt_skills = {receipt.get("skill") for receipt in state.get("skill_receipts", [])}
    missing_receipts = sorted(required_skills - receipt_skills)
    if missing_receipts:
        errors.append(f"required skill receipts missing: {', '.join(missing_receipts)}")

    _check_receipt_records(
        state,
        required_skills=required_skills,
        current_phase=current_phase,
        verify_live_evidence=verify_live_evidence,
        repo_root=repo_root,
        errors=errors,
    )

    if not verify_live_evidence:
        return
    invalid_current_receipts = sorted(
        required_skills - valid_receipt_skills(state, current_phase, repo_root=repo_root)
    )
    if invalid_current_receipts:
        errors.append(
            "required skill receipts are missing, stale, or for another phase: "
            + ", ".join(invalid_current_receipts)
        )


def _check_knowledge_plan(state: dict[str, Any], errors: list[str]) -> None:
    knowledge_plan = state.get("knowledge_plan", {})
    status = knowledge_plan.get("status")
    if status not in VALID_KNOWLEDGE_PLAN_STATUSES:
        errors.append("knowledge_plan.status is invalid")
    if "summary" not in knowledge_plan or not isinstance(knowledge_plan.get("summary"), str):
        errors.append("knowledge_plan.summary must be a string")


def _check_environment_and_confirmations(state: dict[str, Any], errors: list[str]) -> None:
    environment = state.get("environment", {})
    required_env = set(environment.get("required_groups", []))
    checked_env = set(environment.get("checked_groups", []))
    missing_env = sorted(required_env - checked_env)
    if missing_env:
        errors.append(f"required env groups not checked: {', '.join(missing_env)}")

    for confirmation in state.get("confirmations", []):
        status = confirmation.get("status")
        if status in {"required", "rejected"}:
            action = confirmation.get("action", confirmation.get("id", "<unknown>"))
            errors.append(f"confirmation not satisfied: {action} ({status})")


def _check_artifact_entries(
    state: dict[str, Any], profile: dict[str, Any] | None, root: Path, errors: list[str]
) -> None:
    for artifact in state.get("artifacts", []):
        artifact_id = artifact.get("id", "<unknown>")
        for field in ARTIFACT_REQUIRED:
            if field not in artifact:
                errors.append(f"artifact {artifact_id} missing field: {field}")
        validation = artifact.get("validation", {})
        if "status" not in validation:
            errors.append(f"artifact {artifact_id} missing validation.status")
        path = str(artifact.get("path", "")).strip()
        if path:
            try:
                resolve_managed_repo_path(path, _managed_roots(profile)[0], root=root)
            except ValueError as exc:
                errors.append(f"artifact {artifact_id} has invalid output path: {exc}")


def check_global_state(
    state: dict[str, Any],
    *,
    verify_live_evidence: bool = True,
    repo_root: Path | None = None,
    profile: dict[str, Any] | None = None,
) -> list[str]:
    errors: list[str] = []
    root = repo_root or AGENT_NEXT_ROOT

    _check_identity(state, root, errors)
    current_phase = normalize_phase(str(state.get("phase", "")), state.get("entry"), root=root)
    _check_skills(
        state,
        current_phase=current_phase,
        verify_live_evidence=verify_live_evidence,
        repo_root=repo_root,
        errors=errors,
    )
    _check_knowledge_plan(state, errors)
    _check_environment_and_confirmations(state, errors)
    _check_artifact_entries(state, profile, root, errors)

    errors.extend(check_repository_evidence_records(state))
    errors.extend(check_artifact_validation_records(state, repo_root=repo_root, profile=profile))
    errors.extend(check_templated_artifacts(state, repo_root=repo_root, profile=profile))
    errors.extend(check_test_case_artifacts(state, repo_root=repo_root, profile=profile))
    if verify_live_evidence:
        errors.extend(check_recorded_reference_paths(state, repo_root=repo_root, profile=profile))
        errors.extend(lint_run_state_traceability(state, repo_root=repo_root))

    return errors


def check_phase_skills(
    state: dict[str, Any],
    rule: dict[str, Any],
    phase: str,
    *,
    repo_root: Path | None = None,
) -> list[str]:
    errors: list[str] = []
    required_skills = set(rule.get("required_skills", []))
    required_skills.add(ROUTER_SKILL)

    declared = set(state.get("required_skills", []))
    loaded = set(state.get("loaded_skills", []))
    receipts = valid_receipt_skills(state, phase, repo_root=repo_root)

    missing_declared = sorted(required_skills - declared)
    if missing_declared:
        errors.append(f"phase {phase} must declare required skills: {', '.join(missing_declared)}")

    missing_loaded = sorted(required_skills - loaded)
    if missing_loaded:
        errors.append(
            f"phase {phase} requires skills resolved at prepare time: "
            f"{', '.join(missing_loaded)}"
        )

    missing_receipts = sorted(required_skills - receipts)
    if missing_receipts:
        errors.append(f"phase {phase} requires skill receipts: {', '.join(missing_receipts)}")

    any_skills = rule.get("required_skills_any", [])
    if any_skills:
        if not any(skill in declared and skill in loaded and skill in receipts for skill in any_skills):
            errors.append(
                f"phase {phase} requires at least one loaded skill from: {', '.join(any_skills)}"
            )

    return errors


def check_planned_route(state: dict[str, Any], phase: str) -> list[str]:
    """Hold the recorded plan and capability to the phase the run is in.

    The plan is what the operator asked for and the current capability is what
    the last `run` selected.  Both are written by earlier steps, so a gate that
    never reads them would accept a run whose route and phase disagree.
    """

    errors: list[str] = []
    plan = state.get("plan") or []
    capability = str(state.get("current_capability", "")).strip()
    if not plan and not capability:
        return errors
    planned = {str(step.get("capability_id", "")) for step in plan}
    if capability and planned and capability not in planned:
        errors.append(f"current capability {capability} is not part of the recorded plan")
    if plan and phase not in {str(step.get("phase", "")) for step in plan}:
        errors.append(f"phase {phase} is not part of the recorded plan")
    return errors


def check_phase_rules(
    state: dict[str, Any], *, repo_root: Path | None = None, profile: dict[str, Any] | None = None
) -> list[str]:
    errors: list[str] = []
    entry = state.get("entry")
    phase = normalize_phase(
        str(state.get("phase", "")), entry, root=repo_root or AGENT_NEXT_ROOT
    )
    try:
        rules = load_phase_rules(repo_root or AGENT_NEXT_ROOT)
    except WorkflowRegistryError as exc:
        return [str(exc)]
    rule = rules.get((entry, phase))
    if rule is None:
        return [f"unknown or unsupported phase for entry {entry!r}: {phase!r}"]

    errors.extend(check_predecessor_gate(state, entry, phase, repo_root=repo_root))

    if rule.get("optional") and has_optional_skip(state, phase):
        return errors

    errors.extend(check_phase_skills(state, rule, phase, repo_root=repo_root))

    present_types = artifact_types(state)
    for artifact_type in rule.get("artifact_types", []):
        if artifact_type not in present_types:
            errors.append(f"phase {phase} requires artifact type: {artifact_type}")

    if rule.get("optional"):
        optional_types = rule.get("optional_artifact_types", [])
        prefixes = rule.get("require_note_prefixes", [])
        has_evidence = bool(present_types & set(optional_types)) if optional_types else True
        if prefixes:
            has_evidence = has_evidence or any(has_note(state, prefix) for prefix in prefixes)
        if optional_types and not has_evidence:
            hint_parts = [f"skip note {f'optional_skip:{phase}:'}"]
            if prefixes:
                hint_parts.append(f"note prefixes {', '.join(prefixes)}")
            errors.append(
                f"phase {phase} requires optional artifact types {', '.join(optional_types)} "
                f"or {' or '.join(hint_parts)}"
            )
    elif rule.get("optional_artifact_types"):
        # Non-optional phase that accepts execution evidence via artifact or note.
        optional_types = set(rule.get("optional_artifact_types", []))
        if not (present_types & optional_types):
            for prefix in rule.get("require_note_prefixes", []):
                if has_note(state, prefix):
                    break
            else:
                if not rule.get("require_note_prefixes"):
                    errors.append(
                        f"phase {phase} requires one of artifact types: {', '.join(sorted(optional_types))}"
                    )

    errors.extend(check_planned_route(state, phase))

    if rule.get("knowledge") and not state.get("knowledge_used") and not has_note(state, "knowledge_not_applicable:"):
        errors.append(f"phase {phase} requires knowledge_used or knowledge_not_applicable note")

    if (
        rule.get("repository_evidence")
        and not state.get("repository_evidence")
        and not has_note(state, "repository_not_applicable:")
    ):
        errors.append(f"phase {phase} requires repository_evidence or repository_not_applicable note")

    if rule.get("repository_evidence") and state.get("repository_evidence"):
        records = repository_records(state)
        if records and not any(
            record.get("branch") or record.get("tag") or record.get("commit") or record.get("working_tree_state")
            for record in records
        ):
            errors.append(
                f"phase {phase} requires repository branch, tag, commit, or working_tree_state "
                "when repository_evidence is recorded"
            )

    if rule.get("knowledge_plan_resolved"):
        plan_status = state.get("knowledge_plan", {}).get("status")
        if plan_status not in RESOLVED_KNOWLEDGE_PLAN_STATUSES:
            accepted = ", ".join(sorted(RESOLVED_KNOWLEDGE_PLAN_STATUSES))
            errors.append(
                f"phase {phase} requires knowledge_plan.status to be one of: {accepted} "
                "(pending is not resolved)"
            )

    if rule.get("require_intake_input") and not has_note(state, "intake_input:"):
        errors.append(f"phase {phase} requires intake_input note")

    if rule.get("require_bug_intake") and not has_note(state, "bug_intake:"):
        errors.append(f"phase {phase} requires bug_intake note")

    if rule.get("require_environment_target") and not str(state.get("environment", {}).get("target", "")).strip():
        errors.append(f"phase {phase} requires environment.target")

    if rule.get("require_release_scope_tracks"):
        project = (profile or {}).get("project") or {}
        tracks = project.get("tracks", []) if project.get("id") else state.get("tracks", [])
        if tracks and not release_scope_tracks(state):
            errors.append(f"phase {phase} requires release_scope_tracks")

    always_prefixes = rule.get("require_note_prefixes_always", [])
    if always_prefixes and not any(has_note(state, prefix) for prefix in always_prefixes):
        errors.append(f"phase {phase} requires note prefix: {', '.join(always_prefixes)}")

    prefixes = rule.get("require_note_prefixes", [])
    if prefixes and not rule.get("optional_artifact_types"):
        if not any(has_note(state, prefix) for prefix in prefixes):
            errors.append(f"phase {phase} requires note prefix: {', '.join(prefixes)}")
    elif prefixes and rule.get("optional_artifact_types"):
        if not (present_types & set(rule.get("optional_artifact_types", []))) and not any(
            has_note(state, prefix) for prefix in prefixes
        ):
            errors.append(
                f"phase {phase} requires one of artifact types {', '.join(rule.get('optional_artifact_types', []))} "
                f"or note prefixes {', '.join(prefixes)}"
            )

    if rule.get("traceability") and not state.get("traceability"):
        errors.append(f"phase {phase} requires traceability links")

    for requirement in rule.get("conditional_artifact_requirements", []):
        note_prefix = requirement["note_prefix"]
        note_contains = requirement["note_contains"]
        matching_note = any(
            note.startswith(note_prefix) and note_contains in note
            for note in state.get("notes", [])
        )
        missing_types = set(requirement["artifact_types"]) - present_types
        if matching_note and missing_types:
            errors.append(
                f"phase {phase} requires artifact type: {', '.join(sorted(missing_types))} "
                f"when {note_prefix.rstrip(':')} is {note_contains}"
            )

    return errors


def check_state(
    state: dict[str, Any],
    strict_phase: bool = False,
    *,
    repo_root: Path | None = None,
    profile: dict[str, Any] | None = None,
) -> list[str]:
    errors = check_global_state(state, repo_root=repo_root, profile=profile)
    if strict_phase:
        errors.extend(check_phase_rules(state, repo_root=repo_root, profile=profile))
    return errors


def state_path_from_args(args: argparse.Namespace) -> Path:
    if args.run_id:
        require_safe_run_id(args.run_id)
    if args.state:
        return resolve_repo_path(args.state)
    root = Path(args.root).expanduser().resolve() if args.root else AGENT_NEXT_ROOT
    if args.runs_root is not None:
        base = resolve_repo_path(args.runs_root, root=root)
        run_dir = base / args.run_id
        if not run_dir.resolve().is_relative_to(base.resolve()):
            raise ValueError(f"run id escapes runs root: {args.run_id}")
        return run_dir / "state.json"
    run_dir = resolve_run_dir(root, args.run_id)
    if run_dir is None:
        raise ValueError(
            f"run {args.run_id} does not exist under {root}/outputs/<project>/runs"
        )
    return run_dir / "state.json"


def _repo_root_from_state_path(path: Path) -> Path | None:
    """Repository root for ``.../runs/<run-id>/state.json``.

    A run under ``outputs/<project>/runs/`` walks up to the directory that
    contains ``tools/`` and ``workflows/``. A state file that sits directly in
    ``<root>/runs/<id>/`` — including unit-test fixtures — uses that ``<root>``.
    """

    resolved = path.resolve()
    if resolved.name != "state.json":
        return None
    runs_dir = resolved.parent.parent
    if runs_dir.name != "runs":
        return None
    for candidate in runs_dir.parents:
        if (candidate / "tools").is_dir() and (candidate / "workflows").is_dir():
            return candidate
    return runs_dir.parent


def repo_root_for_gate(path: Path, explicit: str | None) -> Path | None:
    """``--root`` wins. Otherwise infer the root from the state path."""

    if explicit:
        return Path(explicit).expanduser().resolve()
    return _repo_root_from_state_path(path)


def _mirror_artifact_validation(
    artifact_dir: Path, artifact: dict[str, Any]
) -> None:
    """Write the promoted validation back to the manifest that owns it."""
    artifact_id = str(artifact.get("id", "")).strip()
    if not artifact_id:
        return
    manifest = artifact_dir / f"{artifact_id}.json"
    if not manifest.is_file():
        return
    try:
        record = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(record, dict):
        return
    # Only the content verdict moves. ``status: ready`` is the explicit publish
    # step (``gate --mark-ready``), so a passing gate must not make a draft
    # selectable by inventory behind the operator's back.
    record["validation"] = {
        "status": "passed",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "errors": [],
    }
    write_json_atomic(manifest, record)


def _promote_phase_artifacts(
    state: dict[str, Any], phase: str, *, artifact_dir: Path
) -> None:
    """A passing phase gate means that phase's artifacts were content-checked.

    ``check_global_state`` validates every artifact it can, so a pass records
    ``passed`` on the artifacts produced by the gated phase instead of leaving a
    ``pending`` value that never changes again.
    """
    for artifact in state.get("artifacts", []):
        if artifact.get("producer_phase") != phase:
            continue
        validation = artifact.setdefault("validation", {})
        if validation.get("status") == "passed":
            continue
        validation["status"] = "passed"
        validation["details"] = f"passed by the {phase} stage gate"
        _mirror_artifact_validation(artifact_dir, artifact)


def _summarize_errors(errors: list[str], limit: int = 3) -> str:
    if not errors:
        return ""
    shown = "; ".join(errors[:limit])
    remaining = len(errors) - limit
    return f"{shown} (+{remaining} more)" if remaining > 0 else shown


def _phase_or_raw(state: dict[str, Any], *, root: Path | None = None) -> str:
    raw = str(state.get("phase", ""))
    try:
        return normalize_phase(raw, state.get("entry"), root=root)
    except ValueError:
        return raw


def _fail_phase_artifacts(
    state: dict[str, Any], phase: str, errors: list[str], *, artifact_dir: Path
) -> None:
    """Record the gate's verdict on the artifacts it just rejected.

    Only artifacts the gate names in an error are marked failed, and a published
    (passed) artifact is never downgraded by a later gate run.
    """

    for artifact in state.get("artifacts", []):
        if artifact.get("producer_phase") != phase:
            continue
        if artifact.get("validation", {}).get("status") == "passed":
            continue
        artifact_id = str(artifact.get("id", ""))
        relevant = [error for error in errors if artifact_id and artifact_id in error]
        if not relevant:
            continue
        artifact["validation"] = {
            "status": "failed",
            "details": _summarize_errors(relevant),
        }
        manifest = artifact_dir / f"{artifact_id}.json"
        if not manifest.is_file():
            continue
        try:
            record = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        record["validation"] = {
            "status": "failed",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "errors": relevant[:10],
        }
        write_json_atomic(manifest, record)


def write_gate_result(
    path: Path,
    state: dict[str, Any],
    errors: list[str],
    *,
    promote_artifacts: bool = False,
    repo_root: Path | None = None,
) -> None:
    phase = _phase_or_raw(state, root=repo_root)
    artifact_dir = path.parent / "artifacts"
    if not errors and promote_artifacts:
        _promote_phase_artifacts(state, phase, artifact_dir=artifact_dir)
    elif errors and promote_artifacts:
        _fail_phase_artifacts(state, phase, errors, artifact_dir=artifact_dir)
    result = {
        "phase": phase,
        "status": "failed" if errors else "passed",
        "checks": [
            {
                "name": "stage_gate",
                "status": "failed" if errors else "passed",
                "details": "; ".join(errors) if errors else "all checks passed",
            }
        ],
    }
    append_event(
        state,
        "gate",
        phase=phase,
        status="failed" if errors else "passed",
        capability=str(state.get("current_capability", "")) or None,
        details=_summarize_errors(errors),
    )
    gate_results = state.setdefault("gate_results", [])
    for index, existing in enumerate(gate_results):
        if existing.get("phase") == result["phase"]:
            gate_results[index] = result
            break
    else:
        gate_results.append(result)
    write_json_atomic(path, state)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        help="Repository root. Overrides the root inferred from the state path.",
    )
    parser.add_argument("--state", type=Path)
    parser.add_argument("--run-id")
    parser.add_argument(
        "--runs-root",
        type=Path,
        help="Explicit runs directory. Omit it to use outputs/<project>/runs.",
    )
    parser.add_argument("--entry")
    parser.add_argument("--phase")
    parser.add_argument("--global-only", action="store_true")
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args()
    if not args.state and not args.run_id:
        parser.error("one of --state or --run-id is required")
    return args


def main() -> int:
    try:
        args = parse_args()
        path = state_path_from_args(args)
        if not path.is_file():
            print(f"ERROR run state not found: {path}")
            return 1
        with file_lock(path):
            state = load_state(path)
            if args.entry and args.entry != state.get("entry"):
                print(
                    f"ERROR --entry {args.entry} does not match the run entry "
                    f"{state.get('entry')}; change phase with agent-next run"
                )
                return 2
            if args.phase:
                normalized = normalize_phase(args.phase, state.get("entry") or args.entry)
                if normalized != state.get("phase"):
                    print(
                        f"ERROR --phase would move the run from {state.get('phase')!r} "
                        f"to {normalized!r}; change phase with agent-next run"
                    )
                    return 2
            repo_root = repo_root_for_gate(path, args.root)
            if repo_root is None:
                print(
                    "ERROR cannot infer the repository root from "
                    f"{path}; pass --root <repo-root> so manifests can be compared"
                )
                return 2
            errors = check_state(state, strict_phase=not args.global_only, repo_root=repo_root)
            if not args.no_write:
                write_gate_result(
                    path,
                    state,
                    errors,
                    promote_artifacts=not args.global_only,
                    repo_root=repo_root,
                )
    except (OSError, ValueError, LockTimeoutError, json.JSONDecodeError) as exc:
        print(f"ERROR {exc}")
        return 1
    if args.format == "json":
        print(json.dumps({"status": "failed" if errors else "passed", "errors": errors}, indent=2))
    elif errors:
        print("FAILED")
        for error in errors:
            print(f"- {error}")
    else:
        print("PASSED")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
