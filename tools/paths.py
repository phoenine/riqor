#!/usr/bin/env python3
"""Resolve repo-relative paths against the agent-next package root.

This repository root *is* the agent-next package. Run state, config, and
knowledge store paths relative to this root (for example `knowledge/shop/_index.md`).
Legacy values prefixed with `agent-next/` are still accepted when reading.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

AGENT_NEXT_ROOT = Path(__file__).resolve().parents[1]
LEGACY_LOGICAL_ROOT_NAME = "agent-next"

REPO_TOP_LEVEL_DIRS = frozenset(
    {
        "config",
        "docs",
        "outputs",
        "schemas",
        "skills",
        "templates",
        "tools",
        "workflows",
    }
)


def strip_legacy_prefix(path: str | Path) -> Path:
    """Remove a leading legacy `agent-next/` prefix when present."""
    candidate = Path(path)
    if candidate.parts and candidate.parts[0] == LEGACY_LOGICAL_ROOT_NAME:
        return Path(*candidate.parts[1:])
    return candidate


PROJECT_PROFILES_DIR = Path("config")
PROFILE_SUFFIXES = (".yaml", ".yml")


def is_project_profile_reference(value: str | Path) -> bool:
    """True when ``value`` names a profile by id instead of by path."""

    text = str(value)
    if text.endswith(PROFILE_SUFFIXES):
        return False
    return "/" not in text and "\\" not in text


def resolve_project_profile_path(value: str | Path, *, root: Path) -> Path:
    """Resolve a profile id (``demo``) or a profile path against ``root``."""

    candidate = Path(value)
    if candidate.is_absolute():
        return candidate
    if is_project_profile_reference(candidate):
        return root / PROJECT_PROFILES_DIR / f"{candidate}.yaml"
    return root / candidate


def available_project_profiles(root: Path) -> list[str]:
    directory = root / PROJECT_PROFILES_DIR
    if not directory.is_dir():
        return []
    return sorted(path.stem for path in directory.glob("*.yaml"))


def configured_project_profiles(root: Path) -> list[dict]:
    """Profiles discovered for commands that are given only a run id."""

    if __package__ in {None, ""}:
        try:
            from contracts import ContractError, load_yaml, validate_project_profile
        except ModuleNotFoundError:
            from tools.contracts import ContractError, load_yaml, validate_project_profile
    else:
        from .contracts import ContractError, load_yaml, validate_project_profile

    profiles = []
    for directory in (root / PROJECT_PROFILES_DIR, root):
        for path in sorted(directory.glob("*")):
            if path.suffix not in PROFILE_SUFFIXES or not path.is_file():
                continue
            try:
                profile = load_yaml(path)
            except (ContractError, UnicodeError):
                continue
            if not validate_project_profile(profile):
                profiles.append(profile)
    return profiles


def resolve_repo_path(path: str | Path, *, root: Path | None = None) -> Path:
    """Map a repo-relative (or legacy logical) path to a filesystem path.

    - Absolute paths are returned unchanged.
    - Paths starting with `agent-next/` map to `<root>/<remainder>`.
    - Other relative paths are joined to `<root>/`.
    """
    package_root = root or AGENT_NEXT_ROOT
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    return package_root / strip_legacy_prefix(candidate)


def resolve_managed_repo_path(
    path: str | Path,
    managed_dir: str,
    *,
    root: Path | None = None,
) -> Path:
    """Resolve a repo-relative path and require it to stay in one managed directory."""
    package_root = root or AGENT_NEXT_ROOT
    candidate = Path(path)
    if candidate.is_absolute():
        raise ValueError(f"path must be repo-relative under {managed_dir}/: {candidate}")
    resolved = resolve_repo_path(candidate, root=package_root)
    managed_root = (package_root / managed_dir).resolve()
    if not resolved.resolve().is_relative_to(managed_root):
        raise ValueError(f"path must stay under {managed_dir}/: {candidate}")
    return resolved


def as_repo_path(path: str | Path, *, root: Path | None = None) -> str:
    """Return a stable repo-relative path from the package root."""
    package_root = root or AGENT_NEXT_ROOT
    candidate = strip_legacy_prefix(path)
    resolved = candidate if candidate.is_absolute() else resolve_repo_path(candidate, root=package_root)
    try:
        relative = resolved.resolve().relative_to(package_root.resolve())
    except ValueError:
        return candidate.as_posix()
    return relative.as_posix()


# Backward-compatible alias used by existing tools.
as_logical_path = as_repo_path


def artifacts_root(profile: dict | None = None) -> Path:
    """Repo-relative root that holds one project's deliverables.

    A profile may name it; the default keeps every project under `outputs/`.
    """

    value = ((profile or {}).get("artifacts") or {}).get("root") or "outputs"
    return Path(value)


def workspace_relative(project_id: str, profile: dict | None = None) -> Path:
    """The per-project workspace, relative to the repository root.

    ``artifacts.root`` may already end with the project id; it is never doubled.
    """

    base = artifacts_root(profile)
    parts = base.parts
    if parts and parts[-1] == project_id:
        return base
    return base / project_id


@dataclass(frozen=True)
class ProjectWorkspace:
    """Every directory a project owns, derived from one base path."""

    base: Path
    runs: Path
    knowledge: Path
    repositories: Path
    env_file: Path


def workspace_for(root: Path, profile: dict) -> ProjectWorkspace:
    """The single derivation of a project's workspace directories."""

    base = workspace_relative(str(profile["project"]["id"]), profile)
    return ProjectWorkspace(
        base=base,
        runs=base / "runs",
        knowledge=base / "knowledge",
        repositories=base / "repositories",
        env_file=base / ".env",
    )


def project_workspace(root: Path, project_id: str, profile: dict | None = None) -> Path:
    """The per-project workspace: deliverables plus knowledge, runs, repositories."""

    return root / workspace_relative(project_id, profile)


def run_dir_candidates(root: Path, run_id: str) -> list[Path]:
    """Where a run may live: `<root>/outputs/<project>/runs/<id>`.

    The retired root-level `runs/<id>` layout is deliberately not searched.
    """

    require_safe_run_id(run_id)
    candidates: dict[Path, None] = {
        path: None for profile in configured_project_profiles(root)
        if (path := root / workspace_for(root, profile).runs / run_id).is_dir()
    }
    # Keep older shallow workspaces discoverable without a local profile.
    for pattern in (
        f"*/runs/{run_id}",
        f"*/*/runs/{run_id}",
        f"*/*/*/runs/{run_id}",
        f"*/*/*/*/runs/{run_id}",
    ):
        for path in sorted(root.glob(pattern)):
            if not path.is_dir():
                continue
            relative = path.relative_to(root)
            if relative.parts[0].startswith(".") or relative.parts[0] == "node_modules":
                continue
            candidates[path] = None
    return list(candidates)


def require_safe_run_id(run_id: str) -> str:
    """Reject a run id that could escape the runs directory."""

    if (
        not run_id
        or run_id in {".", ".."}
        or "/" in run_id
        or "\\" in run_id
        or "\x00" in run_id
        or Path(run_id).name != run_id
    ):
        raise ValueError("run id must be a safe single path segment")
    return run_id


def resolve_run_dir(
    root: Path, run_id: str, *, profile: dict | None = None
) -> Path | None:
    """The only run directory for ``run_id``, or None when it does not exist.

    Two projects must not share a run id: callers would otherwise read
    whichever directory the glob returned first.
    """

    if profile is not None:
        exact = root / workspace_for(root, profile).runs / require_safe_run_id(run_id)
        if exact.is_dir():
            return exact
    candidates = run_dir_candidates(root, run_id)
    if len(candidates) > 1:
        shown = ", ".join(path.relative_to(root).as_posix() for path in candidates)
        raise ValueError(f"run {run_id} exists in more than one project: {shown}")
    return candidates[0] if candidates else None


def run_state_file(
    root: Path, run_id: str, *, profile: dict | None = None
) -> Path | None:
    """Path of an existing run's state file, or None when the run is unknown.

    Runs live in `<root>/outputs/<project>/runs/<id>/`; nothing is looked up in
    the retired root-level `runs/` directory.
    """

    run_dir = resolve_run_dir(root, run_id, profile=profile)
    return run_dir / "state.json" if run_dir is not None else None
