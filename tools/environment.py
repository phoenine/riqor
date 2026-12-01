from __future__ import annotations

try:  # imported as ``tools.<module>``
    from .errors import AgentNextError
except ImportError:  # imported as a flat module (scripts, tests)
    from errors import AgentNextError

import os
import re
from collections.abc import Mapping, MutableMapping
from pathlib import Path

try:  # imported as ``tools.environment``
    from .paths import workspace_relative
except ImportError:  # imported as a flat module
    from paths import workspace_relative


ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Credentials for the tools every project shares (issue tracker, GitLab, chat).
# They belong in the repository root ``.env`` and are the only names the root
# ``.env.example`` advertises.
TOOL_ENV_GROUPS: dict[str, tuple[str, ...]] = {
    "ZENTAO": (
        "ZENTAO_BASE_URL",
        "ZENTAO_PRODUCT_ID",
        "ZENTAO_USERNAME",
        "ZENTAO_PASSWORD",
    ),
    "GITLAB": (
        "GITLAB_BASE_URL",
        "GITLAB_USERNAME",
        "GITLAB_PRIVATE_TOKEN",
        "GITLAB_PROJECT_NAMESPACE",
    ),
    "LARK": ("LARK_APP_ID", "LARK_APP_SECRET"),
}

# Per-project targets and their credentials. They belong in the project's own
# artifacts directory (``outputs/<project>/.env``), not in the shared root file.
PROJECT_ENV_GROUPS: dict[str, tuple[str, ...]] = {
    "TEST_SERVER": (
        "TEST_SERVER_NAME",
        "TEST_SERVER_BASE_URL",
        "TEST_SERVER_SSH_HOST",
        "TEST_SERVER_SSH_PORT",
        "TEST_SERVER_SSH_USER",
        "TEST_SERVER_SSH_PASSWORD",
        "TEST_SERVER_SSH_KEY_PATH",
    ),
    "PG": (
        "PG_HOST",
        "PG_PORT",
        "PG_DATABASE",
        "PG_USERNAME",
        "PG_PASSWORD",
        "PG_SSLMODE",
    ),
    "CK": (
        "CK_HOST",
        "CK_PORT",
        "CK_DATABASE",
        "CK_USERNAME",
        "CK_PASSWORD",
        "CK_SECURE",
    ),
    "RABBITMQ": (
        "RABBITMQ_HOST",
        "RABBITMQ_MGMT_PORT",
        "RABBITMQ_AMQP_PORT",
        "RABBITMQ_USERNAME",
        "RABBITMQ_PASSWORD",
        "RABBITMQ_QUEUE",
    ),
    "MAGE": ("MAGE_BASE_URL", "MAGE_USERNAME", "MAGE_PASSWORD"),
    "REDIS": ("REDIS_HOST", "REDIS_PORT", "REDIS_PASSWORD"),
}

ENV_GROUPS: dict[str, tuple[str, ...]] = {**TOOL_ENV_GROUPS, **PROJECT_ENV_GROUPS}


class EnvironmentFileError(AgentNextError):
    """Raised when a local dotenv file cannot be parsed safely."""


def _parse_value(raw: str, *, line_number: int) -> str:
    value = raw.strip()
    if not value:
        return ""
    if value[0] in {'"', "'"}:
        quote = value[0]
        if len(value) < 2 or value[-1] != quote:
            raise EnvironmentFileError(
                f".env line {line_number}: unterminated quoted value"
            )
        return value[1:-1]
    comment = re.search(r"\s+#", value)
    return value[: comment.start()].rstrip() if comment else value


def project_artifacts_root(profile: dict | None, project: str) -> Path:
    """Directory a project owns, derived like every other workspace path."""

    return workspace_relative(project, profile)


def project_environment_path(
    root: Path, project: str, *, profile: dict | None = None
) -> Path:
    """Project-scoped credentials live beside the project's artifacts."""

    return root / project_artifacts_root(profile, project) / ".env"


def environment_files(
    root: Path, *, project: str | None = None, profile: dict | None = None
) -> list[Path]:
    """Existing dotenv files in layer order, most specific first."""

    candidates: list[Path] = []
    if project:
        candidates.append(project_environment_path(root, project, profile=profile))
    candidates.append(root / ".env")
    return [path for path in candidates if path.exists()]


def _load_dotenv(path: Path, target: MutableMapping[str, str]) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise EnvironmentFileError(f"cannot read {path}: {exc}") from exc

    loaded: list[str] = []
    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise EnvironmentFileError(
                f"{path.name} line {line_number}: expected KEY=VALUE"
            )
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not ENV_KEY.fullmatch(key):
            raise EnvironmentFileError(
                f"{path.name} line {line_number}: invalid variable name {key!r}"
            )
        value = _parse_value(raw_value, line_number=line_number)
        if key not in target:
            target[key] = value
            loaded.append(key)
    return loaded


def declared_env_keys(root: Path) -> list[str]:
    """Keys the repository's `.env.example` declares, in file order."""
    example = root / ".env.example"
    return _load_dotenv(example, {}) if example.is_file() else []


def load_project_environment(
    root: Path,
    *,
    environ: MutableMapping[str, str] | None = None,
    project: str | None = None,
    profile: dict | None = None,
) -> list[str]:
    """Load ``.env`` layers without replacing values already present.

    Order is the project's own ``.env`` first, then the repository root shared
    ``.env``, and a value already in ``target`` (including the process
    environment) is never replaced. Project values therefore override the
    shared tool credentials, while the process environment overrides both.
    """

    target = environ if environ is not None else os.environ
    loaded: list[str] = []
    for path in environment_files(root, project=project, profile=profile):
        loaded.extend(_load_dotenv(path, target))
    return loaded


def discover_groups(
    root: Path, *, environ: Mapping[str, str] | None = None,
    project: str | None = None, profile: dict | None = None,
) -> dict[str, dict[str, object]]:
    """Group the keys the user declared, including groups this CLI does not know.

    Known groups come from ``ENV_GROUPS``; an unknown key is grouped by its
    prefix before the first underscore, so adding ``GITHUB_TOKEN`` to ``.env``
    immediately shows up as a ``GITHUB`` group even though Core has no preset
    for it.
    """
    values: dict[str, str] = {}
    load_project_environment(root, environ=values, project=project, profile=profile)
    declared = [*values, *declared_env_keys(root)]
    if project:
        template = project_environment_path(root, project, profile=profile).with_name(".env.example")
        if template.is_file():
            declared.extend(_load_dotenv(template, {}))
    values.update(os.environ if environ is None else environ)

    def is_set(key: str) -> bool:
        return bool(values.get(key, "").strip())

    groups: dict[str, dict[str, object]] = {}
    for name, variables in ENV_GROUPS.items():
        groups[name] = {
            "names": list(variables),
            "known": True,
            "status": {key: is_set(key) for key in variables},
        }
    known_keys = {key for variables in ENV_GROUPS.values() for key in variables}
    for key in dict.fromkeys(declared):
        if key in known_keys:
            continue
        group = key.split("_", 1)[0].upper()
        if len(group) < 2:
            continue
        entry = groups.setdefault(group, {"names": [], "known": False, "status": {}})
        names = entry["names"]
        if isinstance(names, list) and key not in names:
            names.append(key)
        status = entry["status"]
        if isinstance(status, dict):
            status[key] = is_set(key)
    return groups


def environment_group_status(
    group: str,
    *,
    environ: MutableMapping[str, str] | None = None,
) -> list[tuple[str, bool]]:
    target = environ if environ is not None else os.environ
    variables = ENV_GROUPS.get(group.upper())
    if variables is None:
        raise ValueError(f"unknown environment group: {group}")
    return [(name, bool(target.get(name, "").strip())) for name in variables]
