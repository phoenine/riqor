"""Clone repositories selected for a run or declared in a Project Profile."""

from __future__ import annotations

import base64
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from errors import AgentNextError  # noqa: E402
    from paths import require_safe_run_id, workspace_for  # noqa: E402
    from run_state import parse_kv_record  # noqa: E402
else:
    from .errors import AgentNextError
    from .paths import require_safe_run_id, workspace_for
    from .run_state import parse_kv_record


class RepositorySyncError(AgentNextError):
    """A configured repository cannot be fetched."""


DEFAULT_URL_TEMPLATE = "{base_url}/{project_prefix}/{id}.git"


def repository_entries(profile: Mapping[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    repositories = profile.get("repositories") or {}
    for group, items in repositories.items():
        for item in items or []:
            if isinstance(item, dict):
                entries.append({**item, "group": group})
    return entries


def run_repository_entries(
    root: Path, profile: dict[str, Any], run_id: str, selections: Sequence[str]
) -> list[dict[str, Any]]:
    """Resolve the run's explicit selections into isolated local checkouts."""

    require_safe_run_id(run_id)
    checkout_root = workspace_for(root, profile).repositories / "product" / run_id
    entries: dict[str, dict[str, Any]] = {}
    for selection in selections:
        try:
            selected = parse_kv_record(selection, required=["id", "url"])
        except ValueError as exc:
            raise RepositorySyncError("--repo expects id=NAME,url=CLONE-URL[,branch=BRANCH]") from exc
        if set(selected) - {"id", "url", "branch"}:
            raise RepositorySyncError("--repo supports only id, url, and branch")
        repository_id = selected["id"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", repository_id):
            raise RepositorySyncError("--repo id must be a safe repository name")
        key = repository_id.casefold()
        if key in entries:
            raise RepositorySyncError(f"duplicate run repository id: {repository_id}")
        entries[key] = {
            "id": repository_id,
            "path": (checkout_root / repository_id).as_posix(),
            "remote": {"url": selected["url"]},
        }
        if selected.get("branch"):
            entries[key]["default_branch"] = selected["branch"]
    return list(entries.values())


def _forge(
    profile: Mapping[str, Any] | None, environ: Mapping[str, str] | None = None
) -> dict[str, str | None]:
    """The env group a profile reads, plus what that group currently holds.

    The profile only names the group (``forge.env_group``); host, namespace,
    and token come from that group in ``.env``, so switching forge means
    editing ``.env`` and, at most, this one word.
    """
    env = dict(os.environ if environ is None else environ)
    forge = (profile or {}).get("forge") or {}
    group = str(forge.get("env_group") or "GITLAB").upper()
    return {
        "group": group,
        "base_url": env.get(f"{group}_BASE_URL"),
        "namespace": env.get(f"{group}_PROJECT_NAMESPACE") or env.get(f"{group}_OWNER"),
        "private_token": env.get(f"{group}_PRIVATE_TOKEN"),
        "token": env.get(f"{group}_TOKEN"),
        "username": env.get(f"{group}_USERNAME"),
    }


def _remote(
    entry: Mapping[str, Any],
    profile: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
) -> Mapping[str, Any]:
    remote = entry.get("remote")
    if isinstance(remote, dict) and remote.get("url"):
        return remote
    forge = _forge(profile, environ)
    if forge["base_url"]:
        url = DEFAULT_URL_TEMPLATE.format(
            base_url=str(forge["base_url"]).rstrip("/"),
            project_prefix=str(forge["namespace"] or "").strip("/"),
            id=str(entry.get("id")),
        )
        derived: dict[str, Any] = {"url": url}
        if isinstance(remote, dict):
            derived.update({key: value for key, value in remote.items() if value})
        return derived
    raise RepositorySyncError(
        f"repository {entry.get('id')!r} has no remote.url and no {forge['group']}_BASE_URL: "
        "set it in .env, or record remote.url "
        "(skills/agent-next/references/repository-sync.md)"
    )


def _default_auth(forge: Mapping[str, Any]) -> dict[str, str] | None:
    """How the group's token reaches the host, by convention."""
    if forge["group"] == "GITLAB" and (token := forge["private_token"] or forge["token"]):
        username = forge["username"] or "oauth2"
        encoded = base64.b64encode(f"{username}:{token}".encode()).decode("ascii")
        token_key = "GITLAB_PRIVATE_TOKEN" if forge["private_token"] else "GITLAB_TOKEN"
        return {"token_env": token_key, "header": f"Authorization: Basic {encoded}"}
    if forge["private_token"]:
        return {
            "token_env": f"{forge['group']}_PRIVATE_TOKEN",
            "header": "PRIVATE-TOKEN: {token}",
        }
    if forge["token"]:
        return {
            "token_env": f"{forge['group']}_TOKEN",
            "header": "Authorization: Bearer {token}",
        }
    return None


def _http_origin(url: str) -> tuple[str, str, int] | None:
    try:
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"}:
            return None
        if not parts.hostname or parts.username is not None or parts.query or parts.fragment:
            raise ValueError("invalid HTTP clone URL")
        return parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise RepositorySyncError("HTTP clone URL must use a valid host and contain no credentials, query, or fragment") from exc


def remote_location(
    entry: Mapping[str, Any],
    *,
    profile: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
) -> tuple[str, str | None, str | None]:
    """Return the clone URL and, when credentials apply, (token, header)."""
    env = dict(os.environ if environ is None else environ)
    remote = _remote(entry, profile, env)
    url = str(remote.get("url") or "").strip()
    if not url:
        raise RepositorySyncError(
            f"repository {entry.get('id')!r} has an empty remote.url; "
            "record the clone URL before syncing"
        )
    origin = _http_origin(url)
    forge = _forge(profile, env)
    auth = remote.get("auth")
    if not isinstance(auth, dict) or not auth:
        configured_origin = _http_origin(forge["base_url"]) if forge["base_url"] and origin else None
        auth = (_default_auth(forge) or {}) if origin and origin == configured_origin else {}
    token_env = auth.get("token_env")
    header = auth.get("header")
    if token_env and not header:
        raise RepositorySyncError(
            f"repository {entry.get('id')!r} declares auth.token_env without auth.header"
        )
    token = env.get(str(token_env)) if token_env else None
    if token_env and not token:
        raise RepositorySyncError(f"{token_env} is not set")
    if token and not header:
        raise RepositorySyncError(
            f"repository {entry.get('id')!r} has a token but no auth.header; "
            "say how the host expects it"
        )
    declared_http = bool(
        origin
        and forge["base_url"]
        and origin == _http_origin(forge["base_url"])
        and origin[0] == "http"
    )
    if token and (origin is None or (origin[0] != "https" and not declared_http)):
        raise RepositorySyncError(
            "token authentication requires an HTTPS clone URL "
            f"(only the host declared as {forge['group']}_BASE_URL may be plain HTTP)"
        )
    if token and header and any(char in header.replace("{token}", token) for char in "\r\n"):
        raise RepositorySyncError("repository authentication header must fit on one line")
    return url, token, str(header) if header else None


def _git_env(url: str, token: str | None, header: str | None) -> dict[str, str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    if token and header:
        env["GIT_CONFIG_COUNT"] = "2"
        env["GIT_CONFIG_KEY_0"] = f"http.{url}.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = header.replace("{token}", token)
        env["GIT_CONFIG_KEY_1"] = f"http.{url}.followRedirects"
        env["GIT_CONFIG_VALUE_1"] = "false"
    return env


def target_path(root: Path, entry: Mapping[str, Any]) -> Path:
    destination = root / str(entry["path"])
    if not destination.resolve().is_relative_to(root.resolve()):
        raise RepositorySyncError("repository destination must stay inside the repository root")
    return destination


def sync_repository(
    root: Path,
    entry: Mapping[str, Any],
    *,
    profile: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
    depth: int | None = None,
) -> str:
    destination = target_path(root, entry)
    if (destination / ".git").exists():
        return "present"
    url, token, header = remote_location(entry, profile=profile, environ=environ)
    remote = _remote(entry, profile, environ)
    branch = entry.get("default_branch")
    depth = depth or int(remote.get("depth") or 1)
    command = ["git", "clone", "--quiet", "--single-branch", f"--depth={depth}"]
    if branch:
        command += ["--branch", str(branch)]
    command += ["--", url, str(destination)]
    destination.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        command, capture_output=True, text=True, env=_git_env(url, token, header), check=False
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        message = detail[-1] if detail else "git failed"
        if token and header:
            credential = header.replace("{token}", token).partition(":")[2].strip()
            if credential:
                message = message.replace(credential.rsplit(" ", 1)[-1], "[redacted]")
            message = message.replace(token, "[redacted]")
        raise RepositorySyncError(
            f"repository {entry.get('id')!r} could not be cloned from {url}: "
            f"{message}"
        )
    return "cloned"


def checkout_revision(root: Path, entry: Mapping[str, Any]) -> str:
    """Check that an existing run checkout still matches its explicit source."""

    destination = target_path(root, entry)
    repository_id = entry["id"]

    def read_git(*args: str) -> str:
        result = subprocess.run(
            ["git", "-C", str(destination), *args], capture_output=True, text=True, check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else ""

    origin = read_git("config", "--get", "remote.origin.url")
    if origin != entry["remote"]["url"]:
        raise RepositorySyncError(f"run checkout {repository_id!r} has a different origin")
    branch = entry.get("default_branch")
    if branch and read_git("symbolic-ref", "--quiet", "--short", "HEAD") != branch:
        raise RepositorySyncError(f"run checkout {repository_id!r} is on a different branch")
    revision = read_git("rev-parse", "--verify", "HEAD")
    if not revision:
        raise RepositorySyncError(f"cannot determine HEAD of run checkout {repository_id!r}")
    return revision


def sync_repositories(
    root: Path,
    profile: Mapping[str, Any],
    *,
    only: Sequence[str] = (),
    entries: Sequence[dict[str, Any]] | None = None,
    dry_run: bool = False,
    environ: Mapping[str, str] | None = None,
) -> list[tuple[str, str]]:
    entries = repository_entries(profile) if entries is None else entries
    if only:
        wanted = set(only)
        unknown = wanted - {str(item.get("id")) for item in entries}
        if unknown:
            raise RepositorySyncError(f"unknown repository id(s): {', '.join(sorted(unknown))}")
        entries = [item for item in entries if str(item.get("id")) in wanted]
    results: list[tuple[str, str]] = []
    for entry in entries:
        repository_id = str(entry.get("id"))
        explicit = isinstance(entry.get("remote"), dict) and bool(entry["remote"].get("url"))
        if not explicit and not _forge(profile, environ).get("base_url"):
            results.append((repository_id, "no remote url"))
            continue
        if not dry_run and (target_path(root, entry) / ".git").exists():
            results.append((repository_id, "present"))
            continue
        if dry_run:
            url, _token, _header = remote_location(entry, profile=profile, environ=environ)
            results.append((repository_id, f"would clone {url}"))
            continue
        results.append(
            (repository_id, sync_repository(root, entry, profile=profile, environ=environ))
        )
    return results
