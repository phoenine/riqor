from __future__ import annotations

try:  # imported as ``tools.<module>``
    from .errors import AgentNextError
except ImportError:  # imported as a flat module (scripts, tests)
    from errors import AgentNextError

import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import yaml

from .contracts import REPOSITORY_ROOT, validate_project_profile
from .environment import PROJECT_ENV_GROUPS


PROJECT_ID_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
TRACK_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*$")
KNOWLEDGE_STARTER_DOMAIN = "general"
KNOWLEDGE_SKELETON_FILES = (
    ("_index.md", "index.md.tmpl"),
    ("_gaps.md", "gaps.md.tmpl"),
    ("README.md", "readme.md.tmpl"),
    ("_page-template.md", "page-template.md.tmpl"),
)
KNOWLEDGE_DOMAIN_TEMPLATE = "domain-index.md.tmpl"
WORKSPACE_RUNTIME_DIRECTORIES = ("config", "schemas", "skills", "templates", "workflows")


class InitError(AgentNextError):
    """Raised when project initialization cannot safely complete."""


@dataclass(frozen=True)
class InitResult:
    profile_path: Path
    env_template_path: Path
    knowledge_root: Path
    source_count: int


def _render_template(name: str, values: dict[str, str]) -> str:
    template = (
        REPOSITORY_ROOT / "templates" / "knowledge" / "standard-product" / name
    ).read_text(encoding="utf-8")
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    return template


def _sources_header(value: dict[str, str]) -> str:
    """The comment block a knowledge source registry starts with."""
    text = _render_template("sources.yaml.tmpl", value)
    return text.split("schema_version:", 1)[0].rstrip("\n") + "\n"


def _seed_workspace_runtime(root: Path) -> list[Path]:
    created: list[Path] = []
    for name in WORKSPACE_RUNTIME_DIRECTORIES:
        source = REPOSITORY_ROOT / name
        destination = root / name
        if destination.exists():
            continue
        shutil.copytree(source, destination)
        created.append(destination)
    return created


def _relative_source(root: Path, source: Path) -> str:
    resolved = source if source.is_absolute() else root / source
    resolved = resolved.resolve()
    try:
        relative = resolved.relative_to(root)
    except ValueError as exc:
        raise InitError(f"source must be located under the repository root: {source}") from exc
    if not resolved.is_file():
        raise InitError(f"source does not exist or is not a file: {source}")
    return relative.as_posix()


def _validate_inputs(
    project_id: str,
    name: str,
    tracks: Sequence[str],
    default_track: str | None,
) -> None:
    if not PROJECT_ID_PATTERN.fullmatch(project_id):
        raise InitError(
            "project id must use lowercase letters, numbers, and single hyphens"
        )
    if not name.strip():
        raise InitError("project name must not be empty")
    if len(set(tracks)) != len(tracks):
        raise InitError("tracks must be unique")
    invalid_tracks = [track for track in tracks if not TRACK_PATTERN.fullmatch(track)]
    if invalid_tracks:
        raise InitError("invalid tracks: " + ", ".join(invalid_tracks))
    if default_track is not None:
        if not tracks:
            raise InitError("default track requires at least one track")
        if default_track not in tracks:
            raise InitError("default track must be listed in tracks")


def _env_template_text(project_id: str) -> str:
    lines = [
        f"# Agent-next environment for project {project_id}",
        "# Copy this file to `.env` in the same directory, then fill the values.",
        "# Only this project's targets belong here; tool credentials (Zentao,",
        "# GitLab, Lark) live in the repository root `.env` and are shared.",
        "# This directory is git-ignored. Never commit real credentials.",
        "",
    ]
    for group, variables in PROJECT_ENV_GROUPS.items():
        lines.append(f"# {group}")
        lines.extend(f"{name}=" for name in variables)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def init_project(
    *,
    root: Path,
    project_id: str,
    name: str,
    tracks: Sequence[str] = (),
    default_track: str | None = None,
    sources: Sequence[Path] = (),
) -> InitResult:
    root = root.resolve()
    if not root.is_dir():
        raise InitError(f"repository root does not exist: {root}")
    _validate_inputs(project_id, name, tracks, default_track)

    profile_relative = Path("config") / f"{project_id}.yaml"
    artifacts_relative = Path("outputs") / project_id
    knowledge_relative = artifacts_relative / "knowledge"
    env_template_relative = artifacts_relative / ".env.example"
    profile_path = root / profile_relative
    env_template_path = root / env_template_relative
    knowledge_root = root / knowledge_relative
    if profile_path.exists():
        raise InitError(f"project profile already exists: {profile_relative}")
    if knowledge_root.exists():
        raise InitError(f"knowledge root already exists: {knowledge_relative}")

    registered_sources = [_relative_source(root, source) for source in sources]
    profile = {
        "schema_version": 1,
        "project": {
            "id": project_id,
            "name": name.strip(),
        },
        "knowledge": {
            "root": knowledge_relative.as_posix(),
            "template": "standard-product",
            "index": (knowledge_relative / "_index.md").as_posix(),
        },
        "artifacts": {"root": artifacts_relative.as_posix()},
        "repositories": {
            "product": [],
            "automation": [],
            "tools": [],
        },
    }
    if tracks:
        profile["project"]["tracks"] = list(tracks)
    if default_track:
        profile["project"]["default_track"] = default_track
    profile_errors = validate_project_profile(profile)
    if profile_errors:
        raise InitError("generated profile is invalid: " + "; ".join(profile_errors))

    gaps_summary = (
        "Background sources are registered but have not been synthesized into "
        "confirmed knowledge."
        if registered_sources
        else "No background sources have been provided."
    )
    template_values = {
        "today": datetime.now().date().isoformat(),
        "project_id": project_id,
        "project_name": name.strip(),
        "gaps_summary": gaps_summary,
        "knowledge_root": knowledge_relative.as_posix(),
        "domain": KNOWLEDGE_STARTER_DOMAIN,
    }

    created_knowledge = False
    created_profile = False
    created_env_template = False
    created_artifacts_root = False
    created_runtime: list[Path] = []
    try:
        created_runtime = _seed_workspace_runtime(root)
        (root / artifacts_relative).mkdir(parents=True, exist_ok=False)
        for directory in ("runs", "repositories/automation", "repositories/product", "repositories/tools"):
            (root / artifacts_relative / directory).mkdir(parents=True, exist_ok=True)
        knowledge_root.mkdir(parents=True, exist_ok=True)
        created_knowledge = True
        for filename, template_name in KNOWLEDGE_SKELETON_FILES:
            (knowledge_root / filename).write_text(
                _render_template(template_name, template_values), encoding="utf-8"
            )
        domain_root = knowledge_root / "domains" / KNOWLEDGE_STARTER_DOMAIN
        domain_root.mkdir(parents=True, exist_ok=True)
        (domain_root / "_index.md").write_text(
            _render_template(KNOWLEDGE_DOMAIN_TEMPLATE, template_values), encoding="utf-8"
        )
        sources_document = {
            "schema_version": 1,
            "project_id": project_id,
            "sources": [
                {"type": "document", "reference": source, "status": "registered"}
                for source in registered_sources
            ],
        }
        (knowledge_root / "_sources.yaml").write_text(
            _sources_header(template_values)
            + yaml.safe_dump(sources_document, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )

        profile_path.parent.mkdir(parents=True, exist_ok=True)
        profile_path.write_text(
            yaml.safe_dump(profile, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        created_profile = True
        env_template_path.parent.mkdir(parents=True, exist_ok=True)
        created_artifacts_root = True
        env_template_path.write_text(
            _env_template_text(project_id), encoding="utf-8"
        )
        created_env_template = True
    except OSError as exc:
        if created_profile:
            profile_path.unlink(missing_ok=True)
        if created_env_template:
            env_template_path.unlink(missing_ok=True)
        if created_artifacts_root and not any(env_template_path.parent.iterdir()):
            env_template_path.parent.rmdir()
        if created_knowledge:
            shutil.rmtree(knowledge_root)
        for directory in reversed(created_runtime):
            shutil.rmtree(directory)
        raise InitError(f"cannot initialize project: {exc}") from exc

    return InitResult(
        profile_path=profile_relative,
        env_template_path=env_template_relative,
        knowledge_root=knowledge_relative,
        source_count=len(registered_sources),
    )
