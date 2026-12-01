from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .automation_provider import (
    AutomationProviderError,
    consumer_dependency,
    load_automation_provider,
)
from .artifacts import load_template_registry
from .contracts import (
    ContractError,
    load_markdown_frontmatter,
    load_yaml,
    validate_schema,
    validate_project_profile,
)
from .knowledge import (
    DEFAULT_KNOWLEDGE_IGNORE,
    check_backlinks,
    validate_knowledge_page,
    validate_knowledge_pages,
)
from .paths import workspace_relative
from .planner import load_capabilities
from .workflow_registry import load_workflows


@dataclass
class DoctorReport:
    checks: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _check_automation_provider(
    profile: dict, root: Path, report: DoctorReport, capability: str
) -> None:
    try:
        binding = load_automation_provider(
            root=root, profile=profile, capability=capability
        )
    except AutomationProviderError as exc:
        report.errors.append(f"{capability} automation: {exc}")
        return
    repository = binding.repository
    skill = str(binding.integration["skill"])
    dependency = consumer_dependency(binding)
    report.checks.append(
        f"{capability} automation {repository['id']} skill={skill}"
    )
    destination = root / repository["path"]
    if not destination.exists():
        report.checks.append(
            f"{capability} automation pending preparation {repository['path']}"
        )
        return
    manifest = destination / binding.provider["consumer"]["manifest"]
    if not manifest.is_file():
        report.errors.append(
            f"{capability} automation: prepared repository lacks consumer manifest: "
            f"{manifest}"
        )
        return
    if dependency not in manifest.read_text(encoding="utf-8"):
        report.errors.append(
            f"{capability} automation: consumer dependency is not configured: {manifest}"
        )
        return
    report.checks.append(f"{capability} automation prepared {repository['path']}")


def _check_workspace_paths(profile: dict, report: DoctorReport) -> None:
    """Reject roots that would put deliverables outside the repository."""

    project_id = str(profile["project"]["id"])
    artifacts_root = str((profile.get("artifacts") or {}).get("root", "") or "")
    knowledge_root = Path(str(profile["knowledge"]["root"]))
    index = Path(str(profile["knowledge"]["index"]))
    for label, value in (
        ("artifacts.root", artifacts_root),
        ("knowledge.root", str(knowledge_root)),
        ("knowledge.index", str(index)),
    ):
        if not value:
            continue
        path = Path(value)
        if path.is_absolute() or ".." in path.parts:
            report.errors.append(f"{label} must be a repository-relative path: {value}")
    if not index.is_absolute() and ".." not in index.parts:
        if knowledge_root.parts and knowledge_root not in index.parents:
            report.errors.append(
                f"knowledge.index must live under knowledge.root: "
                f"{index} is not under {knowledge_root}"
            )
    report.checks.append(f"workspace {workspace_relative(project_id, profile)}")


def _backlinks_command(profile: dict) -> str:
    return (
        "python -m tools.knowledge backlinks --root . "
        f"--knowledge-root {profile['knowledge']['root']}"
    )


def _check_knowledge(
    profile: dict,
    root: Path,
    report: DoctorReport,
    *,
    ignore: Sequence[str],
    sample_limit: int,
) -> None:
    knowledge_setting = profile["knowledge"]["root"]
    knowledge_root = (root / knowledge_setting).resolve()
    page_report = validate_knowledge_pages(
        root=root,
        knowledge_root=knowledge_root,
        ignore=ignore,
        sample_limit=sample_limit,
    )

    index_path = root / profile["knowledge"]["index"]
    if index_path.is_file():
        try:
            frontmatter = load_markdown_frontmatter(index_path)
        except (ContractError, OSError, ValueError) as exc:
            report.errors.append(f"knowledge index: {exc}")
        else:
            knowledge_errors = validate_knowledge_page(
                frontmatter,
                page=index_path.relative_to(root).as_posix(),
                root=root,
                knowledge_root=knowledge_root,
                index_level=1,
                has_body_pages=page_report.body_pages > 0,
            )
            if knowledge_errors:
                report.errors.extend(
                    f"knowledge index: {error}" for error in knowledge_errors
                )
            else:
                report.checks.append(f"knowledge index {index_path.relative_to(root)}")
    elif page_report.scanned:
        report.errors.append(f"knowledge index does not exist: {index_path}")
    else:
        report.checks.append(f"knowledge directory empty or absent {knowledge_setting}")

    if page_report.issues:
        report.errors.append(page_report.summary())
        report.errors.extend(
            f"knowledge page: {sample}" for sample in page_report.sample_lines()
        )
    elif page_report.scanned:
        report.checks.append(page_report.summary())
    elif index_path.is_file():
        report.checks.append("knowledge pages none (index only)")

    sources_path = (root / knowledge_setting) / "_sources.yaml"
    if sources_path.is_file():
        try:
            sources = load_yaml(sources_path)
        except ContractError as exc:
            report.errors.append(str(exc))
        else:
            report.errors.extend(
                f"knowledge sources: {error}"
                for error in validate_schema(sources, "knowledge-sources")
            )

    backlinks = check_backlinks(
        root=root, knowledge_root=knowledge_root, ignore=ignore
    )
    if backlinks.required:
        try:
            backlinks_path = (
                backlinks.path.resolve().relative_to(root.resolve()).as_posix()
            )
        except ValueError:
            backlinks_path = backlinks.path.as_posix()
        command = _backlinks_command(profile)
        if not backlinks.exists:
            report.errors.append(
                f"knowledge backlinks missing: {backlinks_path}; generate with: {command}"
            )
        elif not backlinks.matches:
            report.errors.append(
                f"knowledge backlinks out of date: {backlinks_path}; "
                f"regenerate with: {command}"
            )
        else:
            report.checks.append(f"knowledge backlinks {backlinks_path}")


def run_doctor(
    project_file: Path,
    root: Path,
    *,
    knowledge_ignore: Sequence[str] | None = None,
    knowledge_sample_limit: int = 5,
) -> DoctorReport:
    report = DoctorReport()
    try:
        profile = load_yaml(project_file)
    except ContractError as exc:
        report.errors.append(str(exc))
        return report

    profile_errors = validate_project_profile(profile)
    if profile_errors:
        report.errors.extend(f"project profile: {error}" for error in profile_errors)
        return report

    project_id = profile["project"]["id"]
    report.checks.append(f"project {project_id}")
    _check_workspace_paths(profile, report)
    if report.errors:
        return report
    automation_capabilities = {
        str(capability)
        for repository in profile.get("repositories", {}).get("automation", [])
        for capability in repository.get("capabilities", [])
    }
    for capability in sorted(automation_capabilities):
        _check_automation_provider(profile, root, report, capability)

    _check_knowledge(
        profile,
        root,
        report,
        ignore=DEFAULT_KNOWLEDGE_IGNORE + tuple(knowledge_ignore or ()),
        sample_limit=knowledge_sample_limit,
    )

    workflows = load_workflows(root)
    if workflows.errors:
        report.errors.extend(f"workflows: {error}" for error in workflows.errors)
        return report
    if not workflows.records:
        report.errors.append(f"no workflow manifests found under {root / 'workflows'}")
        return report

    capabilities: list[tuple[Path, dict]] = []
    for workflow_id in sorted(workflows.records):
        registry = load_capabilities(root, workflow=workflow_id)
        report.errors.extend(registry.errors)
        capabilities.extend((root / record.path, record.metadata) for record in registry.records)

    if not report.errors:
        report.checks.append(f"capabilities {len(capabilities)}")
    templates = load_template_registry(root)
    if templates.errors:
        report.errors.extend(f"artifact templates: {error}" for error in templates.errors)
    else:
        report.checks.append(f"artifact templates {len(templates.templates)}")
        for capability_file, capability in capabilities:
            template_id = capability.get("template")
            if not template_id:
                continue
            template = templates.templates.get(template_id)
            relative = capability_file.relative_to(root)
            if template is None:
                report.errors.append(f"{relative}: unknown artifact template {template_id}")
            elif template.artifact_type not in capability["produces"]:
                report.errors.append(
                    f"{relative}: template {template_id} produces "
                    f"{template.artifact_type}, not {capability['produces']}"
                )
    return report
