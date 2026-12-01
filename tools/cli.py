from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Sequence

from .artifacts import (
    ArtifactActionError,
    attach_artifact_inputs,
    gate_artifact,
    scaffold_artifact,
)
from .automation_prepare import (
    AutomationPrepareError,
    prepare_automation,
    render_automation_implementation,
    select_automation_inputs,
)
from .automation_provider import consumer_dependency
from .bootstrap import InitError, init_project
from .contracts import ContractError, load_yaml, validate_project_profile
from .doctor import run_doctor
from .environment import (
    ENV_GROUPS,
    EnvironmentFileError,
    declared_env_keys,
    environment_files,
    environment_group_status,
    load_project_environment,
)
from .integrations import advise, render as render_integration
from .inventory import load_inventory
from .jsonio import LockTimeoutError
from .knowledge import KnowledgeError, confirm_proposals, pending_proposals
from .lifecycle import (
    LifecycleError,
    explain_run,
    gate_run,
    load_run,
    plan_target_errors,
    prepare_run,
    record_plan,
    record_run_evidence,
    run_status,
)
from .paths import (
    available_project_profiles,
    is_project_profile_reference,
    resolve_project_profile_path,
)
from .planner import build_plan, load_capabilities
from .repositories import RepositorySyncError, checkout_revision, run_repository_entries, sync_repositories
from .registration import RegistrationError, register_existing_artifact
from .skill_drift import main as skill_drift_main


def _resolve_project_file(root: Path, value: Path) -> tuple[Path, list[str]]:
    """Accept a profile id (``config/<id>.yaml``) or a path."""

    resolved = resolve_project_profile_path(value, root=root)
    if is_project_profile_reference(value) and not resolved.exists():
        available = available_project_profiles(root)
        hint = ", ".join(available) if available else "none"
        return resolved, [f"unknown project profile: {value}; available: {hint}"]
    return resolved, []


def _project_profile(root: Path, project_file: Path) -> tuple[dict | None, list[str]]:
    project_file, errors = _resolve_project_file(root, project_file)
    if errors:
        return None, errors
    try:
        profile = load_yaml(project_file.resolve())
    except ContractError as exc:
        return None, [str(exc)]
    errors = validate_project_profile(profile)
    return (profile if not errors else None), errors


def _environment_project(
    root: Path, args: argparse.Namespace
) -> tuple[str | None, dict | None]:
    """Resolve the project whose env layer applies, and its profile when known."""

    value = getattr(args, "project", None) or getattr(args, "profile", None)
    if value is None:
        return None, None
    path = resolve_project_profile_path(value, root=root)
    try:
        profile = load_yaml(path)
    except ContractError:
        return (str(value) if is_project_profile_reference(value) else None), None
    if not isinstance(profile, dict):
        return None, None
    project = profile.get("project")
    project_id = project.get("id") if isinstance(project, dict) else None
    fallback = str(value) if is_project_profile_reference(value) else None
    return (str(project_id) if project_id else fallback), profile


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-next")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser("doctor", help="validate a project and local contracts")
    doctor.add_argument("--project", required=True, type=Path)
    doctor.add_argument("--root", type=Path, default=Path.cwd())

    environment = subparsers.add_parser(
        "env", help="show configured environment variables without values"
    )
    environment.add_argument("--group", choices=sorted(ENV_GROUPS))
    environment.add_argument(
        "--declared",
        action="store_true",
        help="list the keys .env.example declares, with whether each is set",
    )
    environment.add_argument(
        "--advise",
        action="store_true",
        help="recommend the CLI and skill for each configured group",
    )
    environment.add_argument(
        "--project",
        type=Path,
        help="project profile id or path; also loads <artifacts.root>/.env",
    )
    environment.add_argument("--root", type=Path, default=Path.cwd())

    initialize = subparsers.add_parser(
        "init", help="create a project and optional context storage"
    )
    initialize.add_argument("--project-id", required=True)
    initialize.add_argument("--name", required=True)
    initialize.add_argument("--track", action="append", dest="tracks")
    initialize.add_argument("--default-track")
    initialize.add_argument("--source", action="append", type=Path, default=[])
    initialize.add_argument("--root", type=Path, default=Path.cwd())

    prepare_automation = subparsers.add_parser(
        "prepare-automation",
        help="prepare a Profile-selected automation project for eligible classified cases",
    )
    prepare_automation.add_argument("--project", required=True, type=Path)
    prepare_automation.add_argument("--classification-artifact", required=True)
    prepare_automation.add_argument("--test-cases-artifact", required=True)
    prepare_automation.add_argument("--implementation-artifact", required=True)
    prepare_automation.add_argument("--run-id", required=True)
    prepare_automation.add_argument("--workflow", default="feature-quality")
    prepare_automation.add_argument("--capability", default="automation-prepare")
    prepare_automation.add_argument("--repository-id")
    prepare_automation.add_argument(
        "--automation-target",
        choices=("api", "web"),
        default="api",
        help="classified automation target and provider capability",
    )
    prepare_automation.add_argument(
        "--no-install",
        action="store_true",
        help="create or verify the consumer project without resolving dependencies",
    )
    prepare_automation.add_argument("--root", type=Path, default=Path.cwd())

    repositories = subparsers.add_parser(
        "repositories",
        help="clone repositories selected for a run or declared in its profile",
    )
    repositories.add_argument("--project", required=True, type=Path)
    repositories.add_argument("--run-id", help="existing run receiving the selected checkouts and Git revisions")
    repositories.add_argument(
        "--repo", action="append", default=[], metavar="ID-AND-URL",
        help="select id=NAME,url=CLONE-URL[,branch=BRANCH] for this run (repeatable)",
    )
    repositories.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="REPOSITORY-ID",
        help="sync only these repositories (repeatable)",
    )
    repositories.add_argument(
        "--dry-run",
        action="store_true",
        help="resolve the remotes and report what would be cloned",
    )
    repositories.add_argument("--root", type=Path, default=Path.cwd())

    inventory = subparsers.add_parser("inventory", help="inspect current artifacts")
    inventory.add_argument("--project", required=True, type=Path)
    inventory.add_argument("--scope")
    inventory.add_argument("--root", type=Path, default=Path.cwd())

    register = subparsers.add_parser(
        "register", help="register an existing local source file as an artifact"
    )
    register.add_argument("--project", required=True, type=Path)
    register.add_argument("--artifact-id", required=True)
    register.add_argument("--type", required=True, dest="artifact_type")
    register.add_argument("--scope", required=True)
    register.add_argument("--content", required=True, type=Path)
    register.add_argument("--source-artifact", action="append", default=[])
    register.add_argument("--track", action="append", dest="tracks")
    register.add_argument(
        "--ready",
        action="store_true",
        help="explicitly mark the registered input ready for downstream planning",
    )
    register.add_argument(
        "--revise",
        action="store_true",
        help="publish a new revision of an artifact that is already registered",
    )
    register.add_argument("--run-id", help="registry run id; defaults to import-<project-id>")
    register.add_argument("--root", type=Path, default=Path.cwd())

    plan = subparsers.add_parser("plan", help="plan dependencies for an artifact goal")
    plan.add_argument("--project", required=True, type=Path)
    plan.add_argument("--scope", required=True)
    plan.add_argument("--goal", required=True)
    plan.add_argument(
        "--input",
        action="append",
        default=[],
        metavar="ID@REVISION",
        help="choose one of several ready artifacts of the same type",
    )
    plan.add_argument("--workflow")
    plan.add_argument(
        "--run-id", help="record the computed plan and goal on this run"
    )
    plan.add_argument("--root", type=Path, default=Path.cwd())

    run = subparsers.add_parser("run", help="prepare Run State for a capability")
    run.add_argument("--project", required=True, type=Path)
    run.add_argument("--workflow", required=True)
    run.add_argument("--capability", required=True)
    run.add_argument("--run-id", required=True)
    run.add_argument("--goal", help="artifact type this run works towards")
    run.add_argument("--track", action="append", dest="tracks")
    run.add_argument("--root", type=Path, default=Path.cwd())

    scaffold = subparsers.add_parser("scaffold", help="create a draft artifact")
    scaffold.add_argument("--project", required=True, type=Path)
    scaffold.add_argument("--workflow", required=True)
    scaffold.add_argument("--capability", required=True)
    scaffold.add_argument("--scope", required=True)
    scaffold.add_argument("--artifact-id", required=True)
    scaffold.add_argument("--run-id", required=True)
    scaffold.add_argument("--source-artifact", action="append", default=[])
    scaffold.add_argument("--track", action="append", dest="tracks")
    scaffold.add_argument(
        "--revise",
        action="store_true",
        help="reopen a published artifact as a new draft revision",
    )
    scaffold.add_argument("--root", type=Path, default=Path.cwd())

    gate = subparsers.add_parser(
        "gate",
        help="run the artifact validator and the current stage gate; "
        "--mark-ready publishes a passing artifact",
    )
    gate.add_argument("--project", required=True, type=Path)
    gate.add_argument("--artifact-id")
    gate.add_argument("--run-id")
    gate.add_argument("--mark-ready", action="store_true")
    gate.add_argument("--root", type=Path, default=Path.cwd())

    record = subparsers.add_parser("record", help="record local phase evidence for a run")
    record.add_argument("--run-id", required=True)
    record.add_argument("--project", type=Path, help="project profile or id for a custom workspace")
    record.add_argument("--knowledge-used", action="append", default=[])
    record.add_argument("--knowledge-plan-status")
    record.add_argument("--knowledge-plan-summary")
    record.add_argument("--knowledge-plan-evidence", action="append", default=[])
    record.add_argument("--knowledge-proposal", action="append", type=Path, default=[])
    record.add_argument(
        "--repository",
        action="append",
        default=[],
        help="kind=dev,name=repo,path=repositories/dev/repo[,commit=...]",
    )
    record.add_argument(
        "--repository-evidence",
        action="append",
        default=[],
        help="repo=name,evidence_type=file,reference=path[,supports=id1|id2]",
    )
    record.add_argument("--required-env", action="append", default=[])
    record.add_argument("--checked-env", action="append", default=[])
    record.add_argument("--target")
    record.add_argument(
        "--confirmation",
        action="append",
        default=[],
        help="id=...,action=...,status=required|confirmed|rejected|not_required",
    )
    record.add_argument(
        "--trace",
        action="append",
        default=[],
        help="from=REQ-001,to=RISK-001,relation=mitigated_by",
    )
    record.add_argument("--note", action="append", default=[])
    record.add_argument("--root", type=Path, default=Path.cwd())

    status = subparsers.add_parser("status", help="show Run State and current gate blockers")
    status.add_argument("--run-id", required=True)
    status.add_argument(
        "--project", type=Path, help="project profile or id for a custom workspace"
    )
    status.add_argument("--root", type=Path, default=Path.cwd())

    explain = subparsers.add_parser("explain", help="explain the selected workflow route")
    explain.add_argument("--run-id", required=True)
    explain.add_argument(
        "--project", type=Path, help="project profile or id for a custom workspace"
    )
    explain.add_argument("--root", type=Path, default=Path.cwd())

    knowledge = subparsers.add_parser(
        "knowledge", help="preview or confirm reusable knowledge proposals"
    )
    knowledge.add_argument("--project", required=True, type=Path)
    knowledge.add_argument("--run-id", required=True)
    knowledge.add_argument("--source-artifact")
    knowledge.add_argument("--confirm", action="store_true")
    knowledge.add_argument("--confirmed-by", default="user")
    knowledge.add_argument("--root", type=Path, default=Path.cwd())

    skills = subparsers.add_parser(
        "skills", help="compare distributed skills with a read-only profile copy"
    )
    skills.add_argument("--profile-skills", type=Path)
    skills.add_argument("--ignore", type=Path)
    skills.add_argument("--json", action="store_true")
    skills.add_argument("--extra-skills", action="store_true")
    skills.add_argument("--fail-on-drift", action="store_true")
    skills.add_argument("--root", type=Path, default=Path.cwd())
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _main(argv)
    except LockTimeoutError as exc:
        print(f"ERROR {exc}")
        return 1


def _main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = args.root.resolve()
    project_id, project_profile = _environment_project(root, args)
    try:
        load_project_environment(
            root, project=project_id, profile=project_profile
        )
    except EnvironmentFileError as exc:
        print(f"ERROR {exc}")
        return 1

    handler = _COMMANDS.get(args.command or "")
    if handler is None:
        raise AssertionError(f"unhandled command: {args.command}")
    return handler(root, args, project_id, project_profile)


def _command_env(
    root: Path,
    args: argparse.Namespace,
    project_id: str | None,
    project_profile: dict | None,
) -> int:
    for path in environment_files(
        root, project=project_id, profile=project_profile
    ):
        try:
            shown = path.relative_to(root).as_posix()
        except ValueError:
            shown = str(path)
        print(f"SOURCE {shown}")
    try:
        if args.advise:
            for advice in advise(root, project=project_id, profile=project_profile):
                print(render_integration(advice))
            return 0
        if args.declared:
            print("SOURCE .env.example")
            for name in declared_env_keys(root):
                print(f"{'SET' if os.environ.get(name) else 'EMPTY'} {name}")
            return 0
    except EnvironmentFileError as exc:
        print(f"ERROR {exc}")
        return 1
    groups = [args.group] if args.group else sorted(ENV_GROUPS)
    for group in groups:
        configured = 0
        for name, is_set in environment_group_status(group):
            configured += int(is_set)
            print(f"{'SET' if is_set else 'EMPTY'} {name}")
        print(f"GROUP {group} configured={configured}/{len(ENV_GROUPS[group])}")
    return 0


def _project_default_tracks(profile: dict) -> list[str]:
    """Return the tracks a new artifact should carry, or [] when none are declared."""
    project = profile.get("project") or {}
    declared = project.get("tracks") or []
    if not declared:
        return []
    return [project.get("default_track") or declared[0]]


def _command_init(
    root: Path,
    args: argparse.Namespace,
    project_id: str | None,
    project_profile: dict | None,
) -> int:
    tracks = list(args.tracks or [])
    default_track = args.default_track or (tracks[0] if tracks else None)
    try:
        result = init_project(
            root=root,
            project_id=args.project_id,
            name=args.name,
            tracks=tracks,
            default_track=default_track,
            sources=args.source,
        )
    except InitError as exc:
        print(f"ERROR {exc}")
        return 1
    print(f"OK created project profile {result.profile_path}")
    print(f"OK created project env template {result.env_template_path}")
    print(f"OK initialized optional project context {result.knowledge_root}")
    print(f"OK registered sources {result.source_count}")
    return 0


def _command_run_read(
    root: Path,
    args: argparse.Namespace,
    project_id: str | None,
    project_profile: dict | None,
) -> int:
    if args.project is not None:
        project_profile, errors = _project_profile(root, args.project)
        if errors:
            for error in errors:
                print(f"ERROR project profile: {error}")
            return 1
    try:
        if args.command == "record":
            path = record_run_evidence(
                root=root,
                run_id=args.run_id,
                knowledge_used=args.knowledge_used,
                knowledge_plan_status=args.knowledge_plan_status,
                knowledge_plan_summary=args.knowledge_plan_summary,
                knowledge_plan_evidence=args.knowledge_plan_evidence,
                notes=args.note,
                knowledge_proposal_files=args.knowledge_proposal,
                repositories=args.repository,
                repository_evidence=args.repository_evidence,
                required_environment=args.required_env,
                checked_environment=args.checked_env,
                environment_target=args.target,
                confirmations=args.confirmation,
                traceability=args.trace,
                profile=project_profile,
            )
            print(f"OK recorded evidence {path.relative_to(root)}")
            return 0
        if args.command == "status":
            state, blockers = run_status(
                root, args.run_id, profile=project_profile
            )
            plan = state.get("plan") or []
            print(
                f"RUN {args.run_id} project={state.get('project_id')} "
                f"tracks={','.join(state.get('tracks', []))} "
                f"entry={state.get('entry')} phase={state.get('phase')}"
            )
            print(f"CAPABILITY {state.get('current_capability') or '-'}")
            print(
                f"GOAL {state.get('goal') or '-'} "
                f"scope={state.get('plan_scope') or '-'} "
                f"steps={len(plan)}"
            )
            print(
                f"ARTIFACTS {len(state.get('artifacts', []))} "
                f"GATES {len(state.get('gate_results', []))}"
            )
            for blocker in blockers:
                print(f"BLOCKED {blocker}")
            print(
                "READY current phase gate can pass"
                if not blockers
                else f"BLOCKERS {len(blockers)}"
            )
            return 0 if not blockers else 1
        explanation = explain_run(root, args.run_id, profile=project_profile)
    except (LifecycleError, OSError, ValueError) as exc:
        print(f"ERROR {exc}")
        return 1
    print(
        f"ROUTE run={args.run_id} workflow={explanation['workflow']} "
        f"phase={explanation['phase']}"
    )
    print(f"PHASE_DOC {explanation['phase_doc']}")
    print("SKILLS " + ", ".join(explanation["required_skills"]))
    for artifact in explanation["artifacts"]:
        print(
            f"ARTIFACT {artifact.get('id')} type={artifact.get('type')} "
            f"path={artifact.get('path')}"
        )
    for blocker in explanation["blockers"]:
        print(f"BLOCKED {blocker}")
    return 0 if not explanation["blockers"] else 1


def _command_skills(
    root: Path,
    args: argparse.Namespace,
    project_id: str | None,
    project_profile: dict | None,
) -> int:
    argv = ["--repo-root", str(root)]
    if args.profile_skills is not None:
        argv += ["--profile-skills", str(args.profile_skills)]
    if args.ignore is not None:
        argv += ["--ignore", str(args.ignore)]
    for flag in ("--json", "--extra-skills", "--fail-on-drift"):
        attribute = flag[2:].replace("-", "_")
        if getattr(args, attribute):
            argv.append(flag)
    return skill_drift_main(argv)


def _command_knowledge(
    root: Path,
    args: argparse.Namespace,
    project_id: str | None,
    project_profile: dict | None,
) -> int:
    profile, profile_errors = _project_profile(root, args.project)
    if profile_errors:
        for error in profile_errors:
            print(f"ERROR project profile: {error}")
        return 1
    assert profile is not None
    try:
        _path, state = load_run(root, args.run_id, profile=profile)
        proposals = pending_proposals(state, args.source_artifact)
        if not args.confirm:
            for proposal in proposals:
                print(
                    f"PROPOSED {proposal['path']} type={proposal.get('type', 'unknown')} "
                    f"source={proposal.get('source_artifact', 'unknown')}"
                )
            print(f"OK pending knowledge proposals {len(proposals)}")
            return 0
        if not args.source_artifact:
            print("BLOCKED --confirm requires --source-artifact")
            return 1
        written = confirm_proposals(
            root=root,
            profile=profile,
            run_id=args.run_id,
            source_artifact=args.source_artifact,
            confirmed_by=args.confirmed_by,
        )
    except (KnowledgeError, LifecycleError) as exc:
        print(f"BLOCKED {exc}")
        return 1
    for path in written:
        print(f"OK confirmed knowledge {path}")
    return 0


def _command_prepare_automation(
    root: Path,
    args: argparse.Namespace,
    project_id: str | None,
    project_profile: dict | None,
) -> int:
    profile, profile_errors = _project_profile(root, args.project)
    if profile_errors:
        for error in profile_errors:
            print(f"ERROR project profile: {error}")
        return 1
    assert profile is not None
    try:
        selection = select_automation_inputs(
            root=root,
            profile=profile,
            classification_artifact_id=args.classification_artifact,
            test_cases_artifact_id=args.test_cases_artifact,
            repository_id=args.repository_id,
            automation_target=args.automation_target,
        )
        registry = load_capabilities(root, workflow=args.workflow)
        if registry.errors:
            raise AutomationPrepareError(
                "invalid capability registry: " + "; ".join(registry.errors)
            )
        capability = next(
            (
                item
                for item in registry.records
                if item.capability_id == args.capability
            ),
            None,
        )
        if capability is None:
            raise AutomationPrepareError(
                f"capability {args.capability} does not exist in workflow {args.workflow}"
            )
        tracks = list(selection.classification.metadata["tracks"])
        prepare_run(
            root=root,
            profile=profile,
            capability=capability,
            run_id=args.run_id,
            tracks=tracks,
            scope_id=selection.classification.scope_id,
        )
        attach_artifact_inputs(
            root=root,
            run_id=args.run_id,
            records=selection.run_inputs,
        )
        result = prepare_automation(
            root=root,
            selection=selection,
            install=not args.no_install,
        )
        if result.status == "skipped":
            record_run_evidence(
                root=root,
                run_id=args.run_id,
                knowledge_used=[],
                knowledge_plan_status=None,
                knowledge_plan_summary=None,
                knowledge_plan_evidence=[],
                notes=[
                    "optional_skip:Optional Case Sync Or Generation:"
                    f"no eligible A0/A1 {args.automation_target} or hybrid cases"
                ],
                profile=profile,
            )
            print(
                f"SKIPPED no A0/A1 {args.automation_target} or hybrid cases"
            )
            return 0
        classification_reference = (
            f"{selection.classification.artifact_id}@{selection.classification.revision}"
        )
        test_cases_reference = (
            f"{selection.test_cases.artifact_id}@{selection.test_cases.revision}"
        )
        source_references = [test_cases_reference, classification_reference]
        current_inventory = load_inventory(root, profile)
        existing = next(
            (
                item
                for item in current_inventory.records
                if item.artifact_id == args.implementation_artifact
            ),
            None,
        )
        if existing is not None:
            if (
                existing.artifact_type != "automation_implementation"
                or existing.scope_id != selection.classification.scope_id
                or existing.metadata["source_artifacts"] != source_references
            ):
                raise AutomationPrepareError(
                    "existing implementation artifact does not match current inputs"
                )
            print(
                f"OK automation project {result.status} "
                f"{result.destination.relative_to(root)}"
            )
            print(f"OK automation implementation reused {existing.path}")
            print("CASES " + ", ".join(result.eligible_cases))
            return 0
        scaffold = scaffold_artifact(
            root=root,
            profile=profile,
            capability=capability,
            scope_id=selection.classification.scope_id,
            artifact_id=args.implementation_artifact,
            source_references=source_references,
            tracks=tracks,
            run_id=args.run_id,
        )
        assert selection.repository is not None
        assert selection.provider is not None
        implementation = render_automation_implementation(
            project_id=profile["project"]["id"],
            repository_id=str(selection.repository["id"]),
            runtime_dependency=consumer_dependency(selection.provider),
            result=result,
            classification_reference=classification_reference,
            test_cases_reference=test_cases_reference,
            installed=not args.no_install,
            automation_target=selection.automation_target,
        )
        (root / scaffold.content_path).write_text(implementation, encoding="utf-8")
    except (AutomationPrepareError, ArtifactActionError, LifecycleError, OSError) as exc:
        print(f"BLOCKED {exc}")
        return 1
    assert result.destination is not None
    print(
        f"OK automation project {result.status} "
        f"{result.destination.relative_to(root)}"
    )
    print(f"OK created automation implementation {scaffold.content_path}")
    print("STATUS draft; review and gate the implementation artifact")
    print("CASES " + ", ".join(result.eligible_cases))
    return 0


def _command_artifacts(
    root: Path,
    args: argparse.Namespace,
    project_id: str | None,
    project_profile: dict | None,
) -> int:
    root = args.root.resolve()
    profile, profile_errors = _project_profile(root, args.project)
    if profile_errors:
        for error in profile_errors:
            print(f"ERROR project profile: {error}")
        return 1
    assert profile is not None
    inventory_report = load_inventory(root, profile)
    if args.command == "inventory":
        records = inventory_report.records
        if args.scope:
            records = [record for record in records if record.scope_id == args.scope]
        for record in records:
            print(
                f"{record.effective_status.upper()} {record.artifact_id} "
                f"type={record.artifact_type} scope={record.scope_id} "
                f"revision={record.revision} path={record.path}"
            )
            for reason in record.reasons:
                print(f"  REASON {reason}")
        for error in inventory_report.errors:
            print(f"ERROR {error}")
        print(f"OK artifacts {len(records)}")
        return 0 if inventory_report.ok else 1

    if args.command == "register":
        tracks = args.tracks or _project_default_tracks(profile)
        try:
            result = register_existing_artifact(
                root=root,
                profile=profile,
                artifact_id=args.artifact_id,
                artifact_type=args.artifact_type,
                scope_id=args.scope,
                content_path=args.content,
                tracks=tracks,
                source_artifacts=args.source_artifact,
                ready=args.ready,
                run_id=args.run_id,
                revise=args.revise,
            )
        except RegistrationError as exc:
            print(f"BLOCKED {exc}")
            return 1
        print(f"OK registered artifact {args.artifact_id} record {result.manifest_path}")
        print(
            "STATUS ready"
            if args.ready
            else "STATUS draft; use gate --artifact-id ... --mark-ready after review"
        )
        return 0

    if args.command == "gate":
        if args.mark_ready and not args.artifact_id:
            print("BLOCKED --mark-ready requires --artifact-id; it publishes one artifact")
            return 1
        if not args.artifact_id:
            if not args.run_id:
                print("BLOCKED gate requires --run-id when --artifact-id is omitted")
                return 1
            try:
                errors = gate_run(root, args.run_id, profile=profile)
            except LifecycleError as exc:
                print(f"BLOCKED {exc}")
                return 1
            for error in errors:
                print(f"BLOCKED {error}")
            if not errors:
                print("OK current phase passed")
            return 0 if not errors else 1
        result = gate_artifact(
            root=root,
            profile=profile,
            artifact_id=args.artifact_id,
            mark_ready=args.mark_ready,
            run_id=args.run_id,
        )
        for error in result.errors:
            print(f"BLOCKED {error}")
        if result.passed:
            action = "marked ready" if result.marked_ready else "passed"
            print(f"OK artifact {result.artifact_id} {action}")
            if result.marked_ready and args.run_id:
                try:
                    _path, state = load_run(
                        root, args.run_id, profile=project_profile
                    )
                except LifecycleError:
                    state = {}
                proposals = pending_proposals(state, result.artifact_id)
                if proposals:
                    print(
                        f"KNOWLEDGE {len(proposals)} proposal(s) remain proposed; "
                        "confirm the requirement only, or preview and explicitly "
                        "confirm knowledge with `agent-next knowledge`"
                    )
        return 0 if result.passed else 1

    registry = load_capabilities(root, workflow=args.workflow)
    if args.command in {"run", "scaffold"}:
        if registry.errors:
            for error in registry.errors:
                print(f"ERROR capability registry: {error}")
            return 1
        capability = next(
            (
                item
                for item in registry.records
                if item.capability_id == args.capability
            ),
            None,
        )
        if capability is None:
            print(
                f"ERROR capability {args.capability} does not exist in "
                f"workflow {registry.workflow}"
            )
            return 1
        tracks = args.tracks or _project_default_tracks(profile)
        try:
            prepared = prepare_run(
                root=root,
                profile=profile,
                capability=capability,
                run_id=args.run_id,
                tracks=tracks,
                goal=(args.goal or "") if args.command == "run" else "",
                scope_id=args.scope if args.command == "scaffold" else "",
            )
        except LifecycleError as exc:
            print(f"BLOCKED {exc}")
            return 1
        if args.command == "run":
            print(f"OK prepared run state {prepared.state_path}")
            print(
                f"ROUTE entry={prepared.state['entry']} phase={prepared.state['phase']} "
                f"skill={capability.metadata['skill']}"
            )
            if prepared.state.get("goal"):
                print(f"GOAL {prepared.state['goal']}")
            return 0
        try:
            result = scaffold_artifact(
                root=root,
                profile=profile,
                capability=capability,
                scope_id=args.scope,
                artifact_id=args.artifact_id,
                source_references=args.source_artifact,
                tracks=tracks,
                run_id=args.run_id,
                revise=getattr(args, "revise", False),
            )
        except ArtifactActionError as exc:
            print(f"BLOCKED {exc}")
            return 1
        verb = "reopened" if getattr(args, "revise", False) else "created"
        print(f"OK {verb} artifact record {result.manifest_path}")
        print(f"OK created artifact content {result.content_path}")
        return 0

    project_id = str(profile["project"]["id"])
    if args.run_id:
        target_errors = plan_target_errors(
            root=root,
            run_id=args.run_id,
            project_id=project_id,
            workflow_id=registry.workflow or None,
            scope_id=args.scope,
            profile=profile,
        )
        if target_errors:
            for error in target_errors:
                print(f"BLOCKED {error}")
            return 1

    plan_report = build_plan(
        goal=args.goal,
        scope_id=args.scope,
        inventory=inventory_report,
        registry=registry,
        chosen_inputs=getattr(args, "input", []) or [],
    )
    workflow_label = registry.workflow or args.workflow or "unresolved"
    print(
        f"PLAN goal={plan_report.goal} scope={plan_report.scope_id} "
        f"workflow={workflow_label}"
    )
    if plan_report.available_inputs:
        print("AVAILABLE " + ", ".join(plan_report.available_inputs))
    for position, step in enumerate(plan_report.steps, start=1):
        side_effect = f" side_effect={step.action_class}" if step.side_effect else ""
        outputs = ", ".join(step.produces) or "(phase gate)"
        print(
            f"{position}. {step.capability_id} -> {outputs} "
            f"phase={step.phase!r} skill={step.skill} "
            f"reason={step.reason}{side_effect}"
        )
        if step.optional_missing:
            print("   OPTIONAL MISSING " + ", ".join(step.optional_missing))
        if step.inputs:
            print("   INPUTS " + ", ".join(step.inputs))
    if args.run_id and plan_report.ready:
        steps = [
            {
                "capability_id": step.capability_id,
                "title": step.title,
                "workflow": step.workflow,
                "phase": step.phase,
                "skill": step.skill,
                "produces": list(step.produces),
                "requires": list(step.required),
                "reuse_artifacts": list(step.reuse_artifacts),
                "inputs": list(step.inputs),
                "reason": step.reason,
            }
            for step in plan_report.steps
        ]
        try:
            recorded = record_plan(
                root=root,
                run_id=args.run_id,
                goal=plan_report.goal,
                steps=steps,
                scope_id=args.scope or "",
                project_id=project_id,
                workflow_id=registry.workflow or None,
                profile=profile,
            )
        except LifecycleError as exc:
            print(f"BLOCKED cannot record plan: {exc}")
            return 1
        print(f"OK recorded plan for run {args.run_id} at {recorded}")
    for blocker in plan_report.blockers:
        print(f"BLOCKED {blocker}")
    if plan_report.ready and not plan_report.steps:
        print(f"READY {plan_report.goal} already available")
    return 0 if plan_report.ready else 1


def _command_doctor(
    root: Path,
    args: argparse.Namespace,
    project_id: str | None,
    project_profile: dict | None,
) -> int:
    root = args.root.resolve()
    project_file, project_errors = _resolve_project_file(root, args.project)
    if project_errors:
        for error in project_errors:
            print(f"ERROR project profile: {error}")
        return 1
    report = run_doctor(project_file.resolve(), root)
    for check in report.checks:
        print(f"OK {check}")
    for error in report.errors:
        print(f"ERROR {error}")
    return 0 if report.ok else 1


def _command_repositories(
    root: Path,
    args: argparse.Namespace,
    project_id: str | None,
    project_profile: dict | None,
) -> int:
    root = args.root.resolve()
    profile, profile_errors = _project_profile(root, args.project)
    if profile_errors:
        for error in profile_errors:
            print(f"ERROR project profile: {error}")
        return 1
    assert profile is not None
    checkouts: dict[str, tuple[str, str]] = {}
    try:
        if bool(args.run_id) != bool(args.repo) or (args.repo and args.only):
            raise RepositorySyncError("use --run-id with one or more --repo selections, without --only")
        entries = None
        if args.repo:
            load_run(root, args.run_id, profile=profile)
            entries = run_repository_entries(root, profile, args.run_id, args.repo)
            if not args.dry_run:
                sync_repositories(root, profile, entries=entries, dry_run=True)
        results = sync_repositories(
            root,
            profile,
            only=args.only,
            entries=entries,
            dry_run=args.dry_run,
        )
        if entries and not args.dry_run:
            repositories, evidence = [], []
            for entry in entries:
                revision = checkout_revision(root, entry)
                checkouts[entry["id"]] = (entry["path"], revision)
                repositories.append(f"kind=dev,name={entry['id']},path={entry['path']},commit={revision}")
                evidence.append(f"repo={entry['id']},evidence_type=commit,reference={revision}")
            record_run_evidence(
                root=root, run_id=args.run_id, profile=profile,
                knowledge_used=[], knowledge_plan_status=None, knowledge_plan_summary=None,
                knowledge_plan_evidence=[], notes=[], repositories=repositories, repository_evidence=evidence,
            )
    except (RepositorySyncError, LifecycleError, OSError) as exc:
        print(f"BLOCKED {exc}")
        return 1
    for repository_id, status in results:
        checkout = checkouts.get(repository_id)
        details = f" path={checkout[0]} commit={checkout[1]}" if checkout else ""
        print(f"OK {repository_id} {status}{details}")
    return 0


_COMMANDS = {
    "doctor": _command_doctor,
    "env": _command_env,
    "explain": _command_run_read,
    "gate": _command_artifacts,
    "init": _command_init,
    "inventory": _command_artifacts,
    "knowledge": _command_knowledge,
    "plan": _command_artifacts,
    "prepare-automation": _command_prepare_automation,
    "record": _command_run_read,
    "repositories": _command_repositories,
    "register": _command_artifacts,
    "run": _command_artifacts,
    "scaffold": _command_artifacts,
    "skills": _command_skills,
    "status": _command_run_read,
}
