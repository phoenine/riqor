#!/usr/bin/env python3
"""Report drift between the skills this repository distributes and a profile copy.

The repository is the single source of truth for distributed skills: the working
copy under ``~/.hermes/profiles/<profile>/skills/`` is where day-to-day edits
happen, so the two sides silently diverge unless something compares them.

This tool is strictly read-only on both sides — it stats, hashes and reads, and
never writes, renames or links anything under the profile directory. Rows whose
difference is deliberate can be silenced with an explicit ``--ignore`` file that
records a reason; everything else is work that still needs a decision, either
backported into ``skills/<name>/`` or dropped from the profile copy.

Only skills the repository already distributes are compared. Skills that exist
only in the profile (``--extra-skills`` lists them) are project knowledge and
stay out of this repository.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

import yaml

try:
    from .paths import AGENT_NEXT_ROOT
except ImportError:  # `python tools/skill_drift.py` skips the package context
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from paths import AGENT_NEXT_ROOT  # type: ignore[no-redef]

PROFILE_SKILLS_ENV = "AGENT_NEXT_PROFILE_SKILLS"
STATUS_ORDER = {"only_in_profile": 0, "only_in_repo": 1, "modified": 2}


class SkillDriftError(Exception):
    """Raised when the sources config or ignore list is unusable."""


@dataclass(frozen=True)
class DriftEntry:
    skill: str
    path: str
    status: str
    repo_lines: int
    profile_lines: int
    ignored: bool = False
    reason: str = ""


def distributed_skills(repo_root: Path) -> list[str]:
    """Skills this repository ships, discovered by folder — never hard-coded."""
    skills_dir = Path(repo_root) / "skills"
    if not skills_dir.is_dir():
        return []
    return sorted(
        path.name
        for path in skills_dir.iterdir()
        if path.is_dir() and (path / "SKILL.md").is_file()
    )


def resolve_profile_skills(
    repo_root: Path,
    override: Path | None = None,
    *,
    environ: dict[str, str] | None = None,
) -> Path:
    """Pick the profile skills directory: flag, then environment variable."""
    import os

    env = environ if environ is not None else os.environ
    if override is not None:
        return Path(override).expanduser()
    if env.get(PROFILE_SKILLS_ENV):
        return Path(env[PROFILE_SKILLS_ENV]).expanduser()
    raise SkillDriftError(
        f"no profile skills directory: pass --profile-skills or set {PROFILE_SKILLS_ENV}"
    )


def load_ignore(path: Path | None) -> list[dict[str, str]]:
    """Read an ignore list of ``{skill, path, reason}`` rows; globs are allowed."""
    if path is None:
        return []
    candidate = Path(path)
    if not candidate.is_file():
        return []
    data = yaml.safe_load(candidate.read_text(encoding="utf-8")) or []
    if not isinstance(data, list):
        raise SkillDriftError(f"{candidate}: ignore list must be a YAML list")
    entries: list[dict[str, str]] = []
    for index, row in enumerate(data):
        if not isinstance(row, dict) or "skill" not in row:
            raise SkillDriftError(f"{candidate}: entry {index} needs at least a 'skill' key")
        entries.append(
            {
                "skill": str(row["skill"]),
                "path": str(row.get("path", "*")),
                "reason": str(row.get("reason", "")).strip(),
            }
        )
    return entries


def _ignore_reason(skill: str, relpath: str, ignore: list[dict[str, str]]) -> str | None:
    for row in ignore:
        if fnmatch.fnmatchcase(skill, row["skill"]) and fnmatch.fnmatchcase(relpath, row["path"]):
            return row["reason"] or "(no reason recorded)"
    return None


def _files(root: Path) -> dict[str, Path]:
    if not root.is_dir():
        return {}
    return {
        str(path.relative_to(root)): path
        for path in root.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def _line_count(path: Path | None) -> int:
    if path is None:
        return 0
    try:
        return len(path.read_text(encoding="utf-8").splitlines())
    except UnicodeDecodeError:
        return 0


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare(
    repo_root: Path,
    profile_skills: Path,
    *,
    skills: Sequence[str] | None = None,
    ignore: list[dict[str, str]] | None = None,
) -> list[DriftEntry]:
    """Compare one file tree against the other; read-only on both sides."""
    repo_root = Path(repo_root)
    profile_skills = Path(profile_skills)
    ignore_rows = list(ignore or [])
    entries: list[DriftEntry] = []
    for skill in skills if skills is not None else distributed_skills(repo_root):
        repo_files = _files(repo_root / "skills" / skill)
        profile_files = _files(profile_skills / skill)
        for relpath in sorted(set(repo_files) | set(profile_files)):
            repo_file = repo_files.get(relpath)
            profile_file = profile_files.get(relpath)
            if repo_file is None:
                status = "only_in_profile"
            elif profile_file is None:
                status = "only_in_repo"
            elif _digest(repo_file) != _digest(profile_file):
                status = "modified"
            else:
                continue
            reason = _ignore_reason(skill, relpath, ignore_rows)
            entries.append(
                DriftEntry(
                    skill=skill,
                    path=relpath,
                    status=status,
                    repo_lines=_line_count(repo_file),
                    profile_lines=_line_count(profile_file),
                    ignored=reason is not None,
                    reason=reason or "",
                )
            )
    entries.sort(key=lambda entry: (entry.skill, STATUS_ORDER.get(entry.status, 9), entry.path))
    return entries


def extra_profile_skills(repo_root: Path, profile_skills: Path) -> list[str]:
    """Profile skills the repository has no copy of."""
    distributed = set(distributed_skills(repo_root))
    if not Path(profile_skills).is_dir():
        return []
    return sorted(
        path.name
        for path in Path(profile_skills).iterdir()
        if path.is_dir() and (path / "SKILL.md").is_file() and path.name not in distributed
    )


def summarise(entries: list[DriftEntry]) -> dict[str, int]:
    summary = {"total": len(entries), "ignored": 0, "drift": 0}
    for entry in entries:
        summary["ignored" if entry.ignored else "drift"] += 1
    for status in STATUS_ORDER:
        summary[status] = sum(
            1 for entry in entries if entry.status == status and not entry.ignored
        )
    return summary


def _format_table(entries: list[DriftEntry]) -> str:
    width = max((len(entry.path) for entry in entries), default=10)
    lines = []
    for entry in entries:
        flag = "ignore" if entry.ignored else "DRIFT "
        lines.append(
            f"{flag} {entry.skill:22s} {entry.path:{width}s} "
            f"{entry.status:16s} repo={entry.repo_lines:<5d} profile={entry.profile_lines:<5d} "
            f"{entry.reason}"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo-root", type=Path, default=AGENT_NEXT_ROOT)
    parser.add_argument(
        "--profile-skills",
        type=Path,
        default=None,
        help="read-only profile skills directory, e.g. ~/.hermes/profiles/qxzg/skills",
    )
    parser.add_argument("--skill", action="append", default=None, help="limit to one skill")
    parser.add_argument("--ignore", type=Path, default=None, help="YAML ignore list")
    parser.add_argument("--extra-skills", action="store_true", help="list profile-only skills")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--fail-on-drift",
        action="store_true",
        help="exit 1 when an unignored difference exists (default: always exit 0)",
    )
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    try:
        profile_skills = resolve_profile_skills(repo_root, args.profile_skills)
    except SkillDriftError as exc:
        print(f"ERROR {exc}")
        return 2
    if not profile_skills.is_dir():
        print(f"ERROR profile skills directory not found: {profile_skills}")
        return 2
    ignore_path = Path(args.ignore) if args.ignore else None
    try:
        entries = compare(
            repo_root,
            profile_skills,
            skills=args.skill,
            ignore=load_ignore(ignore_path),
        )
    except SkillDriftError as exc:
        print(f"ERROR {exc}")
        return 2

    summary = summarise(entries)
    extras = extra_profile_skills(repo_root, profile_skills) if args.extra_skills else []
    if args.json:
        print(
            json.dumps(
                {
                    "summary": summary,
                    "repo_skills": distributed_skills(repo_root),
                    "profile_skills": str(profile_skills),
                    "ignore_list": str(ignore_path) if ignore_path else None,
                    "extra_profile_skills": extras,
                    "entries": [asdict(entry) for entry in entries],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"repo={repo_root / 'skills'}")
        print(f"profile={profile_skills} (read-only)")
        print(f"ignore={ignore_path or '(none)'}")
        print("")
        if entries:
            print(_format_table(entries))
            print("")
        print(
            f"total={summary['total']} drift={summary['drift']} ignored={summary['ignored']} "
            f"(only_in_profile={summary['only_in_profile']} "
            f"only_in_repo={summary['only_in_repo']} modified={summary['modified']})"
        )
        if extras:
            print(f"profile-only skills ({len(extras)}, not distributed): {', '.join(extras)}")
        verdict = "PASSED (no unignored drift)" if summary["drift"] == 0 else "DRIFT FOUND"
        print(verdict)

    if args.fail_on_drift and summary["drift"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
