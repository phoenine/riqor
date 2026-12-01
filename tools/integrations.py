"""Turn the keys in `.env` into the tools and skills that can serve them.

An Agent should not assume a forge or a tracker: it reads which groups the user
actually configured, then recommends the skill that declares the group and the
CLI command that goes with it. Nothing here is a fixed list of products — a new
group (GitHub, Jira, …) appears as soon as the user adds its keys to `.env`, and
a skill becomes its recommendation by declaring ``requires_env``.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from contracts import ContractError, load_markdown_frontmatter  # noqa: E402
    from environment import ENV_GROUPS, discover_groups  # noqa: E402
    from paths import configured_project_profiles  # noqa: E402
else:
    from .contracts import ContractError, load_markdown_frontmatter
    from .environment import ENV_GROUPS, discover_groups
    from .paths import configured_project_profiles


@dataclass
class SkillMatch:
    skill: str
    cli: str
    present: bool


@dataclass
class IntegrationAdvice:
    group: str
    names: list[str]
    status: dict[str, bool]
    known: bool = False
    skills: list[SkillMatch] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)

    @property
    def configured(self) -> int:
        return sum(1 for value in self.status.values() if value)

    @property
    def total(self) -> int:
        return len(self.names)

    @property
    def state(self) -> str:
        if not self.known:
            return "CONFIGURED" if self.configured else "MISSING"
        required = [name for name in self.names if name not in OPTIONAL]
        if required and all(self.status.get(name) for name in required):
            return "READY"
        return "PARTIAL" if self.configured else "MISSING"

    @property
    def missing(self) -> list[str]:
        return [
            name
            for name in self.names
            if not self.status.get(name) and name not in OPTIONAL and self.known
        ]


# Keys that some operations need but that do not gate the group itself.
OPTIONAL: frozenset[str] = frozenset(
    {"ZENTAO_PRODUCT_ID", "GITLAB_USERNAME", "GITLAB_PROJECT_NAMESPACE"}
)


def _skill_matches(root: Path, *, groups: set[str]) -> dict[str, list[SkillMatch]]:
    """Skills that declare one of these groups in ``requires_env``."""
    matches: dict[str, list[SkillMatch]] = {group: [] for group in groups}
    skills_root = root / "skills"
    if not skills_root.is_dir():
        return matches
    for skill_md in sorted(skills_root.glob("*/SKILL.md")):
        try:
            frontmatter = load_markdown_frontmatter(skill_md)
        except ContractError:
            continue
        declared = frontmatter.get("requires_env") or []
        if isinstance(declared, str):
            declared = [declared]
        cli = str(frontmatter.get("cli") or "").strip()
        name = str(frontmatter.get("name") or skill_md.parent.name)
        for group in declared:
            key = str(group).upper()
            if key not in matches:
                continue
            matches[key].append(
                SkillMatch(
                    skill=name,
                    cli=cli,
                    present=bool(cli) and shutil.which(cli) is not None,
                )
            )
    return matches


def _repository_tools(root: Path, *, project: str | None, profile: dict | None) -> dict[str, list[str]]:
    """Profiles whose forge group is configured, and the command to fetch them."""
    tools: dict[str, list[str]] = {}
    profiles = [profile or {"project": {"id": project}}] if project else configured_project_profiles(root)
    for candidate in profiles:
        forge = candidate.get("forge") or {}
        group = str(forge.get("env_group") or "GITLAB").upper()
        project_id = candidate["project"]["id"]
        command = f"repositories --project {project_id}"
        if not any((candidate.get("repositories") or {}).values()):
            command += " --run-id <run-id> --repo <selection>"
        if command not in tools.setdefault(group, []):
            tools[group].append(command)
    return tools


def advise(
    root: Path, *, environ: Mapping[str, str] | None = None,
    project: str | None = None, profile: dict | None = None,
) -> list[IntegrationAdvice]:
    groups = discover_groups(root, environ=environ, project=project, profile=profile)
    matches = _skill_matches(root, groups=set(groups))
    tools = _repository_tools(root, project=project, profile=profile)
    advice: list[IntegrationAdvice] = []
    for group in sorted(groups):
        entry = groups[group]
        names = list(entry["names"])  # type: ignore[arg-type]
        status = dict(entry["status"])  # type: ignore[arg-type]
        advice.append(
            IntegrationAdvice(
                group=group,
                names=names,
                status=status,
                known=bool(entry["known"]),
                skills=matches.get(group, []),
                tools=tools.get(group, []),
            )
        )
    return advice


def render(advice: IntegrationAdvice) -> str:
    parts = [f"{advice.state} {advice.group} {advice.configured}/{advice.total}"]
    for match in advice.skills:
        where = "present" if match.present else "cli missing"
        parts.append(f"skill={match.skill}({where})")
    if advice.configured and not advice.skills:
        parts.append("skill=none")
    if advice.tools:
        parts.append("tool=" + ",".join(advice.tools))
    if advice.missing:
        parts.append("missing=" + ",".join(advice.missing))
    return " ".join(parts)
