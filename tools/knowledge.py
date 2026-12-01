from __future__ import annotations

try:  # imported as ``tools.<module>``
    from .errors import AgentNextError
except ImportError:  # imported as a flat module (scripts, tests)
    from errors import AgentNextError

import argparse
import fnmatch
import hashlib
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

import yaml

from .contracts import ContractError, load_yaml, load_markdown_frontmatter, validate_schema
from .jsonio import file_lock, write_bytes_atomic
from .run_access import RunAccessError, load_run_for
from .run_state import load_state


class KnowledgeError(AgentNextError):
    """Raised when a knowledge proposal cannot be recorded or confirmed safely."""


RELATION_KINDS: tuple[str, ...] = ("belongs_to", "depends_on")

LEGACY_RELATION_MAP: dict[str, str] = {
    "term": "belongs_to",
    "view": "belongs_to",
    "spec": "depends_on",
    "scenario": "depends_on",
    "related": "depends_on",
    "architecture": "depends_on",
    "flow": "depends_on",
    "runtime": "depends_on",
}

RELATION_MIGRATION_DOC = "schemas/knowledge-page.schema.json"

DEFAULT_KNOWLEDGE_IGNORE: tuple[str, ...] = (
    "_gaps.md",
    "backlinks.md",
    "_page-template.md",
    "README.md",
    "_sources.yaml",
    ".obsidian",
    ".git",
)

BACKLINKS_FILENAME = "backlinks.md"
BACKLINKS_HEADER = "<!-- 由 tools 生成，勿手改。 -->"


@dataclass(frozen=True)
class KnowledgePageIssue:
    path: str
    kind: str
    location: str
    message: str

    def render(self) -> str:
        location = self.location or "$"
        return f"{self.path}: {location}: {self.message}"


@dataclass(frozen=True)
class KnowledgePageReport:
    scanned: int
    validated: int
    skipped: int
    issues: tuple[KnowledgePageIssue, ...]
    sample_limit: int = 5
    body_pages: int = 0

    def by_kind(self) -> dict[str, int]:
        return dict(sorted(Counter(issue.kind for issue in self.issues).items()))

    def summary(self) -> str:
        text = (
            f"knowledge pages: {self.scanned} file(s) scanned, "
            f"{self.validated} validated, {len(self.issues)} error(s)"
        )
        if self.skipped:
            text += f", {self.skipped} skipped"
        counts = self.by_kind()
        if counts:
            text += " (" + ", ".join(f"{kind}={count}" for kind, count in counts.items()) + ")"
        return text

    def sample_lines(self, limit: int | None = None) -> list[str]:
        cap = self.sample_limit if limit is None else max(limit, 0)
        return [issue.render() for issue in self.issues[:cap]]


@dataclass(frozen=True)
class BacklinksReport:
    required: bool
    path: Path
    exists: bool
    matches: bool
    detail: str

    @property
    def ok(self) -> bool:
        return not self.required or (self.exists and self.matches)


@dataclass(frozen=True)
class StalePage:
    path: str
    last_verified: str
    days: int
    days_overdue: int

    def render(self) -> str:
        return (
            f"{self.path}: last_verified {self.last_verified}, {self.days} day(s) old, "
            f"{self.days_overdue} day(s) past the threshold"
        )


@dataclass(frozen=True)
class _KnowledgePage:
    absolute: Path
    relative: str
    frontmatter: dict[str, Any]
    body: str = ""
    is_index: bool = False
    domain: str | None = None


def resolve_knowledge_root(root: Path, knowledge_root: str | Path) -> Path:
    repository_root = root.resolve()
    candidate = Path(knowledge_root)
    if not candidate.is_absolute():
        candidate = repository_root / candidate
    return candidate.resolve()


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _is_ignored(relative: Path, ignore: Sequence[str]) -> bool:
    for raw in ignore:
        pattern = raw.strip()
        if not pattern:
            continue
        if "/" not in pattern:
            if any(fnmatch.fnmatchcase(part, pattern) for part in relative.parts):
                return True
        elif relative.match(pattern):
            return True
    return False


def _is_file_under(path: Path, base: Path) -> bool:
    try:
        resolved = path.resolve()
        resolved.relative_to(base.resolve())
    except (OSError, ValueError):
        return False
    return resolved.is_file()


def _resolve_relation_path(
    root: Path, knowledge_root: str | Path, value: str
) -> tuple[str, bool] | None:
    """Resolve a relation target to a repository-relative path.

    Returns ``None`` for an unsafe path (absolute, ``..``, empty), otherwise
    ``(repository_relative_path, exists)``. Relative paths are tried against
    the repository root first and then against the knowledge root.
    """

    candidate = PurePosixPath(value)
    if not candidate.parts or candidate.is_absolute() or ".." in candidate.parts:
        return None
    repository_root = root.resolve()
    knowledge = resolve_knowledge_root(repository_root, knowledge_root)

    repository_candidate = repository_root.joinpath(*candidate.parts)
    if _is_file_under(repository_candidate, repository_root):
        return repository_candidate.resolve().relative_to(repository_root).as_posix(), True

    knowledge_candidate = knowledge.joinpath(*candidate.parts)
    if _is_file_under(knowledge_candidate, knowledge):
        return knowledge_candidate.resolve().relative_to(repository_root).as_posix(), True

    return candidate.as_posix(), False


def _is_root_index(relative_knowledge: Path) -> bool:
    return relative_knowledge == Path("_index.md")


def _l2_domain(relative_knowledge: Path) -> str | None:
    parts = relative_knowledge.parts
    if len(parts) == 3 and parts[0] == "domains" and parts[2] == "_index.md":
        return parts[1]
    return None


def _markdown_body(text: str) -> str:
    lines = text.splitlines()
    if lines and lines[0] == "---":
        try:
            end = lines.index("---", 1)
        except ValueError:
            return text
        return "\n".join(lines[end + 1 :])
    return text


def _scan_pages(
    *,
    root: Path,
    knowledge_root: str | Path,
    ignore: Sequence[str],
) -> tuple[list[_KnowledgePage], list[KnowledgePageIssue], int]:
    repository_root = root.resolve()
    knowledge = resolve_knowledge_root(repository_root, knowledge_root)
    if not knowledge.is_dir():
        return [], [], 0
    pages: list[_KnowledgePage] = []
    issues: list[KnowledgePageIssue] = []
    skipped = 0
    for path in sorted(knowledge.rglob("*.md"), key=lambda item: item.as_posix()):
        relative_knowledge = path.relative_to(knowledge)
        if _is_root_index(relative_knowledge):
            # L1 routing page: doctor validates it separately with the index rules.
            skipped += 1
            continue
        if _is_ignored(relative_knowledge, ignore):
            skipped += 1
            continue
        try:
            relative = path.resolve().relative_to(repository_root).as_posix()
        except ValueError as exc:
            raise KnowledgeError(
                f"knowledge root must stay under the repository root: {knowledge}"
            ) from exc
        try:
            frontmatter = load_markdown_frontmatter(path)
            body = _markdown_body(path.read_text(encoding="utf-8"))
        except (ContractError, OSError, ValueError) as exc:
            issues.append(KnowledgePageIssue(relative, "frontmatter", "$", str(exc)))
            continue
        pages.append(
            _KnowledgePage(
                path,
                relative,
                frontmatter,
                body=body,
                is_index=relative_knowledge.name == "_index.md",
                domain=_l2_domain(relative_knowledge),
            )
        )
    return pages, issues, skipped


def _issue_kind(location: str, detail: str = "") -> str:
    if location == "$":
        for field in ("domains", "last_verified", "sources"):
            if f"'{field}' is a required property" in detail:
                return field
        if "index page requires" in detail or "index must use type" in detail:
            return "index"
        return "schema"
    root = location.split(".", 1)[0] if location else "$"
    if root == "related":
        return "relation"
    if root == "sources":
        return "source"
    if root in {"domains", "last_verified", "body"}:
        return root
    return "schema"


def _is_suppressed_schema_error(location: str, detail: str) -> bool:
    if re.fullmatch(r"related\.\d+\.relation", location):
        return True
    if re.fullmatch(r"sources\.\d+", location):
        if "'revision' is a required property" in detail:
            return True
        if "is not valid under any of the given schemas" in detail:
            return True
        if "Additional properties are not allowed" in detail and "reference" in detail:
            return True
    if re.fullmatch(r"sources\.\d+\.reference", location):
        return True
    return False


def _index_contract_messages(
    frontmatter: dict[str, Any],
    *,
    level: int,
    domain: str | None,
    has_body_pages: bool,
) -> list[str]:
    messages: list[str] = []
    if frontmatter.get("type") != "index":
        messages.append(
            f"$: L{level} index must use type 'index'; put body pages in their own file"
        )
    if "domains" not in frontmatter:
        messages.append(
            "$: index page requires 'domains' (L1 may use [] on an empty router; "
            "L2 must name its domain)"
        )
    if has_body_pages and not isinstance(
        frontmatter.get("last_verified"), (str, date)
    ):
        messages.append(
            "last_verified: index page requires 'last_verified' when body pages "
            "exist; add 'YYYY-MM-DD'"
        )
    if level == 2 and domain:
        domains = frontmatter.get("domains")
        if isinstance(domains, list) and domain not in domains:
            messages.append(
                f"domains: L2 index for '{domain}' must declare '{domain}' in domains"
            )
    return messages


def _domain_index_body_messages(
    *, page: str, body: str, siblings: Sequence[Path]
) -> list[str]:
    messages: list[str] = []
    for sibling in siblings:
        name = sibling.name
        stem = sibling.stem
        if name in body or stem in body:
            continue
        messages.append(
            f"body: L2 index does not list body page '{name}' under "
            f"'{Path(page).parent.as_posix()}'; add a link or filename so the "
            "domain index lists every page in the domain"
        )
    return messages


def validate_knowledge_page(
    frontmatter: dict[str, Any],
    *,
    page: str = "<knowledge page>",
    root: Path | None = None,
    knowledge_root: str | Path | None = None,
    index_level: int | None = None,
    index_domain: str | None = None,
    has_body_pages: bool = True,
) -> list[str]:
    """Validate one knowledge page and add contract-specific diagnostics.

    Relation and source messages intentionally point at the schema instead of
    silently rewriting legacy values.
    ``index_level`` is 1 for the root routing page and 2 for a domain index;
    the scanner skips only the root index and passes nested indexes here.
    """

    errors = validate_schema(frontmatter, "knowledge-page")
    messages: list[str] = []
    if index_level is not None:
        messages.extend(
            _index_contract_messages(
                frontmatter,
                level=index_level,
                domain=index_domain,
                has_body_pages=has_body_pages,
            )
        )

    sources = frontmatter.get("sources")
    if isinstance(sources, list):
        for index, source in enumerate(sources):
            if not isinstance(source, dict):
                continue
            if "reference" in source:
                messages.append(
                    f"sources.{index}.reference: legacy field reference is not supported; "
                    "use locator, url, or path"
                )
            has_locator = any(
                isinstance(source.get(key), str) and source.get(key, "").strip()
                for key in ("locator", "url", "path")
            )
            if not has_locator:
                messages.append(
                    f"sources.{index}: missing verifiable locator; provide one of locator, "
                    "url, or path (legacy reference is not accepted)"
                )
            revision = source.get("revision")
            if not (isinstance(revision, str) and revision.strip()):
                messages.append(
                    f"sources.{index}: missing revision; record commit sha, wiki version, "
                    "or file hash"
                )

    last_verified = frontmatter.get("last_verified")
    unquoted_yaml_date = isinstance(last_verified, date)
    if unquoted_yaml_date:
        messages.append(
            "last_verified: YAML parsed this as a date object; quote it as "
            "'YYYY-MM-DD' so the contract sees a string"
        )
    if isinstance(last_verified, str):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", last_verified):
            messages.append(
                f"last_verified: {last_verified!r} is not a 'date' (expected YYYY-MM-DD)"
            )
        else:
            try:
                date.fromisoformat(last_verified)
            except ValueError:
                messages.append(
                    f"last_verified: {last_verified!r} is not a 'date' (expected YYYY-MM-DD)"
                )

    related = frontmatter.get("related")
    if isinstance(related, list):
        for index, item in enumerate(related):
            if not isinstance(item, dict):
                continue
            relation = item.get("relation")
            path = item.get("path")
            if isinstance(relation, str) and relation not in RELATION_KINDS:
                messages.append(
                    f"related.{index}.relation: unknown relation '{relation}'; use belongs_to "
                    f"or depends_on (legacy mapping: {RELATION_MIGRATION_DOC})"
                )
            if relation == "belongs_to" and isinstance(path, str):
                if path.endswith(".md") or "/" in path:
                    messages.append(
                        f"related.{index}.path: belongs_to must name a domain, not a page path; "
                        "use depends_on for page dependencies"
                    )
            if (
                relation == "depends_on"
                and isinstance(path, str)
                and root is not None
                and knowledge_root is not None
            ):
                resolved = _resolve_relation_path(root, knowledge_root, path)
                if resolved is None:
                    messages.append(
                        f"related.{index}.path: path must be repository-relative or "
                        f"knowledge-root-relative without '..': {path}"
                    )
                elif not resolved[1]:
                    messages.append(
                        f"related.{index}.path: depends_on target does not exist: {path} "
                        "(resolved against repository root or knowledge root)"
                    )

    filtered = []
    for error in errors:
        location, detail = _split_error(error)
        if _is_suppressed_schema_error(location, detail):
            continue
        if (
            unquoted_yaml_date
            and location == "last_verified"
            and "is not of type 'string'" in detail
        ):
            continue
        filtered.append(error)
    return list(dict.fromkeys(filtered + messages))


def _split_error(error: str) -> tuple[str, str]:
    location, separator, detail = error.partition(": ")
    if not separator:
        return "$", error
    return location, detail


def _domain_siblings(
    directory: Path, ignore: Sequence[str]
) -> list[Path]:
    siblings: list[Path] = []
    for candidate in directory.glob("*.md"):
        if candidate.name == "_index.md":
            continue
        if _is_ignored(Path(candidate.name), ignore):
            continue
        siblings.append(candidate)
    return sorted(siblings, key=lambda item: item.name)


def validate_knowledge_pages(
    *,
    root: Path,
    knowledge_root: str | Path,
    ignore: Sequence[str] = DEFAULT_KNOWLEDGE_IGNORE,
    sample_limit: int = 5,
) -> KnowledgePageReport:
    if sample_limit < 0:
        raise KnowledgeError("knowledge sample limit must be >= 0")
    pages, issues, skipped = _scan_pages(
        root=root, knowledge_root=knowledge_root, ignore=ignore
    )
    validated_pages: list[_KnowledgePage] = []
    structural_skips = 0
    for page in pages:
        siblings = (
            _domain_siblings(page.absolute.parent, ignore) if page.domain else []
        )
        index_level = 2 if page.domain else None
        messages = validate_knowledge_page(
            page.frontmatter,
            page=page.relative,
            root=root.resolve(),
            knowledge_root=knowledge_root,
            index_level=index_level,
            index_domain=page.domain,
            has_body_pages=bool(siblings),
        )
        if page.domain:
            messages.extend(
                _domain_index_body_messages(
                    page=page.relative, body=page.body, siblings=siblings
                )
            )
        if page.domain and not siblings and not messages:
            # A cold-start domain index with no body pages is a structural
            # skeleton, not a validated content page. It still went through the
            # L2 checks above; counting it as skipped keeps init's page count at
            # zero without weakening the populated-domain rules.
            structural_skips += 1
            continue
        validated_pages.append(page)
        for message in messages:
            location, detail = _split_error(message)
            issues.append(
                KnowledgePageIssue(
                    page.relative, _issue_kind(location, detail), location, detail
                )
            )
    issues.sort(key=lambda issue: (issue.path, issue.location, issue.message))
    body_page_issues = sum(
        1 for issue in issues if Path(issue.path).name != "_index.md"
    )
    frontmatter_issues = sum(1 for issue in issues if issue.kind == "frontmatter")
    return KnowledgePageReport(
        scanned=len(validated_pages) + frontmatter_issues,
        validated=len(validated_pages),
        skipped=skipped + structural_skips,
        issues=tuple(issues),
        sample_limit=sample_limit,
        body_pages=sum(1 for page in validated_pages if not page.is_index)
        + body_page_issues,
    )


def _collect_backlinks(
    *,
    root: Path,
    knowledge_root: str | Path,
    ignore: Sequence[str],
) -> dict[str, set[str]]:
    repository_root = root.resolve()
    knowledge = resolve_knowledge_root(repository_root, knowledge_root)
    pages, _issues, _skipped = _scan_pages(
        root=repository_root, knowledge_root=knowledge, ignore=ignore
    )
    links: dict[str, set[str]] = {}
    for page in pages:
        related = page.frontmatter.get("related")
        if not isinstance(related, list):
            continue
        for item in related:
            if not isinstance(item, dict) or item.get("relation") != "depends_on":
                continue
            value = item.get("path")
            if not isinstance(value, str):
                continue
            resolved = _resolve_relation_path(repository_root, knowledge, value)
            if resolved is None or not resolved[1]:
                continue
            target, _exists = resolved
            links.setdefault(target, set()).add(page.relative)
    return links


def render_backlinks(
    *,
    root: Path,
    knowledge_root: str | Path,
    ignore: Sequence[str] = DEFAULT_KNOWLEDGE_IGNORE,
) -> str:
    links = _collect_backlinks(root=root, knowledge_root=knowledge_root, ignore=ignore)
    lines = [
        BACKLINKS_HEADER,
        "",
        "# Knowledge Backlinks",
        "",
        "每条标题是「被依赖页面」，下面列出通过 `related[].relation: depends_on` 依赖它的页面。",
        "路径相对仓库根目录，按字典序排序；重复生成结果一致。",
        "",
    ]
    for target in sorted(links):
        lines.extend([f"## {target}", ""])
        lines.extend(f"- {source}" for source in sorted(links[target]))
        lines.append("")
    if not links:
        lines.extend(["（当前没有被 `depends_on` 引用的知识页。）", ""])
    return "\n".join(lines)


def generate_backlinks(
    *,
    root: Path,
    knowledge_root: str | Path,
    output: Path | None = None,
    ignore: Sequence[str] = DEFAULT_KNOWLEDGE_IGNORE,
) -> Path:
    repository_root = root.resolve()
    knowledge = resolve_knowledge_root(repository_root, knowledge_root)
    target = output or (knowledge / BACKLINKS_FILENAME)
    if not target.is_absolute():
        target = repository_root / target
    try:
        with file_lock(knowledge, lock_path=knowledge / ".index.lock"):
            content = render_backlinks(
                root=repository_root, knowledge_root=knowledge, ignore=ignore
            ).encode("utf-8")
            if not target.is_file() or target.read_bytes() != content:
                _replace_file(target, content)
    except OSError as exc:
        raise KnowledgeError(f"cannot write knowledge backlinks: {exc}") from exc
    return target


def check_backlinks(
    *,
    root: Path,
    knowledge_root: str | Path,
    ignore: Sequence[str] = DEFAULT_KNOWLEDGE_IGNORE,
) -> BacklinksReport:
    repository_root = root.resolve()
    knowledge = resolve_knowledge_root(repository_root, knowledge_root)
    target = knowledge / BACKLINKS_FILENAME
    pages, issues, _skipped = _scan_pages(
        root=repository_root, knowledge_root=knowledge, ignore=ignore
    )
    body_pages = [page for page in pages if not page.is_index]
    if not body_pages and not issues:
        return BacklinksReport(
            False, target, target.is_file(), True, "no body knowledge pages"
        )
    if not target.is_file():
        return BacklinksReport(True, target, False, False, "missing")
    expected = render_backlinks(
        root=repository_root, knowledge_root=knowledge, ignore=ignore
    ).encode("utf-8")
    try:
        actual = target.read_bytes()
    except OSError as exc:
        return BacklinksReport(True, target, True, False, f"unreadable: {exc}")
    if actual != expected:
        return BacklinksReport(True, target, True, False, "out of date")
    return BacklinksReport(True, target, True, True, "matches depends_on")


def stale_pages(
    *,
    root: Path,
    knowledge_root: str | Path,
    max_age_days: int = 90,
    today: date | None = None,
    ignore: Sequence[str] = DEFAULT_KNOWLEDGE_IGNORE,
) -> list[StalePage]:
    if max_age_days < 0:
        raise KnowledgeError("stale threshold must be >= 0 day(s)")
    pages, _issues, _skipped = _scan_pages(
        root=root, knowledge_root=knowledge_root, ignore=ignore
    )
    reference = today or date.today()
    stale: list[StalePage] = []
    for page in pages:
        value = page.frontmatter.get("last_verified")
        if isinstance(value, date):
            value = value.strftime("%Y-%m-%d")
        if not isinstance(value, str):
            continue
        try:
            verified = date.fromisoformat(value)
        except ValueError:
            continue
        age = (reference - verified).days
        if age > max_age_days:
            stale.append(
                StalePage(
                    path=page.relative,
                    last_verified=value,
                    days=age,
                    days_overdue=age - max_age_days,
                )
            )
    return sorted(stale, key=lambda item: item.path)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.knowledge",
        description="Validate and maintain the knowledge contract.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    backlinks = subcommands.add_parser(
        "backlinks", help="generate knowledge/backlinks.md from depends_on relations"
    )
    backlinks.add_argument("--root", type=Path, default=Path("."))
    backlinks.add_argument("--knowledge-root", required=True)
    backlinks.add_argument("--output", type=Path)
    backlinks.add_argument(
        "--ignore",
        action="append",
        metavar="PATTERN",
        help="additional ignore pattern; appends to the default ignore list",
    )

    stale = subcommands.add_parser(
        "stale", help="list pages whose last_verified is older than the threshold"
    )
    stale.add_argument("--root", type=Path, default=Path("."))
    stale.add_argument("--knowledge-root", required=True)
    stale.add_argument("--days", type=int, default=90)
    stale.add_argument("--today", type=date.fromisoformat)
    stale.add_argument("--json", action="store_true")
    stale.add_argument("--fail-on-stale", action="store_true")
    stale.add_argument(
        "--ignore",
        action="append",
        metavar="PATTERN",
        help="additional ignore pattern; appends to the default ignore list",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    ignore = DEFAULT_KNOWLEDGE_IGNORE + tuple(args.ignore or ())
    try:
        if args.command == "backlinks":
            path = generate_backlinks(
                root=args.root,
                knowledge_root=args.knowledge_root,
                output=args.output,
                ignore=ignore,
            )
            print(f"generated {_display_path(path, args.root)}")
            return 0
        stale = stale_pages(
            root=args.root,
            knowledge_root=args.knowledge_root,
            max_age_days=args.days,
            today=args.today,
            ignore=ignore,
        )
        if args.json:
            print(
                json.dumps(
                    [
                        {
                            "path": item.path,
                            "last_verified": item.last_verified,
                            "days": item.days,
                            "days_overdue": item.days_overdue,
                        }
                        for item in stale
                    ],
                    ensure_ascii=False,
                    indent=2,
                )
            )
        elif not stale:
            print(f"no stale knowledge pages (threshold {args.days} day(s))")
        else:
            for item in stale:
                print(item.render())
        return 1 if args.fail_on_stale and stale else 0
    except KnowledgeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())


def load_proposals(
    root: Path,
    proposal_files: Sequence[Path],
    *,
    profile: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    proposals: list[dict[str, Any]] = []
    repository_root = root.resolve()
    for supplied_path in proposal_files:
        path = (
            supplied_path
            if supplied_path.is_absolute()
            else repository_root / supplied_path
        )
        try:
            path.resolve().relative_to(repository_root)
        except ValueError as exc:
            raise KnowledgeError(
                "knowledge proposal must be under the repository root: "
                f"{supplied_path}"
            ) from exc
        try:
            proposal = load_yaml(path)
        except ContractError as exc:
            raise KnowledgeError(str(exc)) from exc
        errors = validate_schema(proposal, "knowledge-proposal")
        if errors:
            raise KnowledgeError(
                f"invalid knowledge proposal {supplied_path}: " + "; ".join(errors)
            )
        logical_path = PurePosixPath(str(proposal["path"]))
        if logical_path.is_absolute() or ".." in logical_path.parts:
            raise KnowledgeError(
                f"knowledge proposal path must be repository-relative: {proposal['path']}"
            )
        if profile is not None:
            knowledge_root = resolve_knowledge_root(root.resolve(), profile["knowledge"]["root"])
            try:
                (root.resolve() / logical_path).resolve().relative_to(knowledge_root)
            except ValueError as exc:
                raise KnowledgeError(
                    f"knowledge proposal must stay under {profile['knowledge']['root']}: "
                    f"{proposal['path']}"
                ) from exc
        record = {key: value for key, value in proposal.items() if key != "schema_version"}
        record["status"] = "proposed"
        proposals.append(record)
    return proposals


def record_proposals(state: dict[str, Any], proposals: Sequence[dict[str, Any]]) -> None:
    records = list(state.get("knowledge_proposed_updates", []))
    for proposal in proposals:
        for index, current in enumerate(records):
            if current.get("path") == proposal["path"]:
                revising = str(proposal.get("intent") or "create") == "revise"
                if current.get("status") == "confirmed" and not revising:
                    raise KnowledgeError(
                        f"knowledge proposal is already confirmed: {proposal['path']}; "
                        "record it with intent: revise to update the page"
                    )
                records[index] = dict(proposal)
                break
        else:
            records.append(dict(proposal))
    state["knowledge_proposed_updates"] = records
    if proposals:
        state["knowledge_plan"]["status"] = "proposed"
        if not state["knowledge_plan"].get("summary"):
            state["knowledge_plan"]["summary"] = (
                f"{len(proposals)} reusable knowledge proposal(s) await confirmation."
            )


def _artifact_id(reference: str) -> str:
    """The id half of ``ID@revision``; a bare id passes through."""
    return str(reference).split("@", 1)[0].strip()


def pending_proposals(
    state: dict[str, Any], source_artifact: str | None = None
) -> list[dict[str, Any]]:
    wanted = _artifact_id(source_artifact) if source_artifact else None
    return [
        item
        for item in state.get("knowledge_proposed_updates", [])
        if item.get("status") == "proposed"
        and (wanted is None or _artifact_id(item.get("source_artifact", "")) == wanted)
    ]


def _archive_page(
    knowledge_root: Path, target: Path, *, preserve: bytes, at: str
) -> Path:
    """Keep the previous body under ``.history`` before a revision overwrites it."""
    relative = target.relative_to(knowledge_root)
    stamp = at.replace(":", "").replace("-", "").split("+", 1)[0][:15]
    name = "__".join(relative.parts)
    history = knowledge_root / ".history" / f"{name}.{stamp}.md"
    history.parent.mkdir(parents=True, exist_ok=True)
    history.write_bytes(preserve)
    return history


def _add_domain_row(body: str, title: str, filename: str, verified: str) -> str:
    """Add the page to the domain's behaviour table, not to the footer."""
    row = f"| {title} | [{filename}]({filename}) | confirmed | {verified} |"
    lines = body.splitlines()
    heading = next(
        (index for index, line in enumerate(lines) if line.strip() == "## 业务行为清单"),
        None,
    )
    if heading is None:
        return body.rstrip("\n") + f"\n- [{title}]({filename})\n"
    end = next(
        (index for index in range(heading + 1, len(lines)) if lines[index].startswith("## ")),
        len(lines),
    )
    table_rows = [
        index
        for index in range(heading + 1, end)
        if lines[index].lstrip().startswith("|")
    ]
    if not table_rows:
        return body.rstrip("\n") + f"\n- [{title}]({filename})\n"
    placeholders = [
        index
        for index in table_rows
        if lines[index].lstrip().startswith("| 待补充")
    ]
    for index in reversed(placeholders):
        del lines[index]
    table_rows = [index for index in table_rows if index not in placeholders]
    lines.insert(table_rows[-1] + 1, row)
    return "\n".join(lines) + "\n"


def _knowledge_id(project_id: str, relative_path: Path) -> str:
    logical = "-".join(relative_path.with_suffix("").parts)
    logical = re.sub(r"[^A-Za-z0-9._-]+", "-", logical).strip("-") or "knowledge"
    return f"{project_id}-{logical}"


def _knowledge_domain(project_id: str, relative_path: Path) -> str:
    parts = relative_path.parts
    if len(parts) >= 3 and parts[0] == "domains":
        return parts[1]
    if len(parts) > 1:
        return parts[0]
    return project_id


def _replace_file(path: Path, content: bytes) -> None:
    write_bytes_atomic(path, content, lock=False)


def confirm_proposals(
    *,
    root: Path,
    profile: dict[str, Any],
    run_id: str,
    source_artifact: str,
    confirmed_by: str,
) -> list[Path]:
    """Create the proposed pages and confirm them on one run, under its lock."""

    repository_root = root.resolve()
    try:
        state_path, _state = load_run_for(repository_root, run_id, profile=profile)
    except RunAccessError as exc:
        raise KnowledgeError(str(exc)) from exc
    knowledge_root = resolve_knowledge_root(repository_root, profile["knowledge"]["root"])
    with file_lock(state_path), file_lock(knowledge_root, lock_path=knowledge_root / ".index.lock"):
        return _confirm_proposals_locked(
            repository_root=repository_root,
            profile=profile,
            run_id=run_id,
            state_path=state_path,
            source_artifact=source_artifact,
            confirmed_by=confirmed_by,
        )


def _confirm_proposals_locked(
    *,
    repository_root: Path,
    profile: dict[str, Any],
    run_id: str,
    state_path: Path,
    source_artifact: str,
    confirmed_by: str,
) -> list[Path]:
    try:
        state = load_state(state_path, run_id)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise KnowledgeError(f"invalid run state: {exc}") from exc

    source = next(
        (
            item
            for item in state.get("artifacts", [])
            if item.get("id") == _artifact_id(source_artifact)
        ),
        None,
    )
    allowed_sources = {"requirement_spec", "bug_report", "regression_report", "change_scope"}
    if source is None or source.get("type") not in allowed_sources:
        raise KnowledgeError(
            "confirmed source must be a requirement_spec, change_scope, bug_report, or "
            f"regression_report: {source_artifact}"
        )
    if source.get("validation", {}).get("status") != "passed":
        raise KnowledgeError(f"source artifact has not passed its gate: {source_artifact}")
    if source.get("type") in {"change_scope", "bug_report", "regression_report"}:
        execution = next(
            (
                item
                for item in state.get("artifacts", [])
                if item.get("type") == "execution_record"
                and item.get("validation", {}).get("status") == "passed"
            ),
            None,
        )
        if execution is None:
            raise KnowledgeError(
                f"{source.get('type')} knowledge needs a passed execution_record in this run: "
                f"{source_artifact}"
            )

    proposals = pending_proposals(state, source_artifact)
    if not proposals:
        raise KnowledgeError(f"no pending knowledge proposals for {source_artifact}")

    knowledge_root = (repository_root / profile["knowledge"]["root"]).resolve()
    index_path = (repository_root / profile["knowledge"]["index"]).resolve()
    if not index_path.is_file():
        raise KnowledgeError(
            f"knowledge index does not exist: {profile['knowledge']['index']}"
        )
    confirmed_at = datetime.now(UTC).isoformat()
    planned: list[tuple[dict[str, Any], Path, str]] = []
    for proposal in proposals:
        missing = [
            field
            for field in ("path", "title", "type", "summary", "content", "source_artifact")
            if not proposal.get(field)
        ]
        if missing:
            raise KnowledgeError(
                f"knowledge proposal {proposal.get('path', '<unknown>')} cannot be confirmed; "
                f"missing: {', '.join(missing)}"
            )
        target = (repository_root / str(proposal["path"])).resolve()
        try:
            relative = target.relative_to(knowledge_root)
        except ValueError as exc:
            raise KnowledgeError(
                f"knowledge proposal must stay under {profile['knowledge']['root']}: {proposal['path']}"
            ) from exc
        intent = str(proposal.get("intent") or "create")
        if intent not in {"create", "revise"}:
            raise KnowledgeError(
                f"knowledge proposal intent must be create or revise: {proposal['path']}"
            )
        existing: dict[str, Any] | None = None
        if intent == "revise":
            if not target.is_file():
                raise KnowledgeError(
                    f"cannot revise a knowledge page that does not exist: {proposal['path']}"
                )
            expected = str(proposal.get("target_revision") or "")
            if not expected:
                raise KnowledgeError(
                    f"revising {proposal['path']} needs target_revision (sha256 of the current page)"
                )
            actual = "sha256:" + hashlib.sha256(target.read_bytes()).hexdigest()
            if expected != actual:
                raise KnowledgeError(
                    f"knowledge page changed since the proposal: {proposal['path']} "
                    f"is at {actual}, proposal expects {expected}"
                )
            existing = load_markdown_frontmatter(target)
        elif target.exists():
            raise KnowledgeError(
                f"knowledge target already exists ({proposal['path']}); "
                "record the proposal with intent: revise and its target_revision to update it"
            )
        source_revision = "sha256:" + hashlib.sha256(
            f"{proposal['title']}\n{proposal['content']}".encode("utf-8")
        ).hexdigest()
        source_entry = {
            "type": "user_confirmation",
            "locator": f"run-state:{run_id}#{source['id']}@{source.get('revision', '1')}",
            "revision": source_revision,
        }
        if existing is None:
            frontmatter = {
                "id": _knowledge_id(profile["project"]["id"], relative),
                "title": proposal["title"],
                "type": proposal["type"],
                "domains": [_knowledge_domain(profile["project"]["id"], relative)],
                "sources": [source_entry],
                "confidence": "confirmed",
                "last_verified": confirmed_at[:10],
            }
            page_title = str(proposal["title"]).strip()
        else:
            frontmatter = dict(existing)
            sources = [item for item in frontmatter.get("sources") or [] if isinstance(item, dict)]
            if source_entry["locator"] not in {
                item.get("locator") for item in sources if isinstance(item, dict)
            }:
                sources.append(source_entry)
            frontmatter["sources"] = sources
            frontmatter.setdefault("id", _knowledge_id(profile["project"]["id"], relative))
            frontmatter.setdefault("title", proposal["title"])
            frontmatter.setdefault("type", proposal["type"])
            frontmatter.setdefault("domains", [_knowledge_domain(profile["project"]["id"], relative)])
            frontmatter["confidence"] = "confirmed"
            frontmatter["last_verified"] = confirmed_at[:10]
            page_title = str(frontmatter.get("title") or proposal["title"]).strip()
        page_errors = validate_schema(frontmatter, "knowledge-page")
        if page_errors:
            raise KnowledgeError(
                f"generated knowledge page is invalid for {proposal['path']}: "
                + "; ".join(page_errors)
            )
        document = (
            "---\n"
            + yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).rstrip()
            + "\n---\n\n# "
            + page_title
            + "\n\n"
            + str(proposal["content"]).strip()
            + "\n"
        )
        planned.append((proposal, target, document, existing is not None, page_title))

    written = [target.relative_to(repository_root) for _p, target, _d, _r, _t in planned]
    for proposal, _target, _document, _revise, _title in planned:
        proposal["status"] = "confirmed"
        proposal["confirmed_by"] = confirmed_by
        proposal["confirmed_at"] = confirmed_at

    heading = "## Confirmed knowledge"

    if not pending_proposals(state):
        state["knowledge_plan"]["status"] = "confirmed"
        state["knowledge_plan"]["confirmed_by"] = confirmed_by
        state["knowledge_plan"]["confirmed_at"] = confirmed_at
    state["knowledge_plan"]["evidence"] = list(
        dict.fromkeys(
            [
                *state["knowledge_plan"].get("evidence", []),
                *(path.as_posix() for path in written),
            ]
        )
    )
    confirmation = {
        "id": f"confirm-requirement-and-knowledge-{source_artifact}",
        "action": f"confirm requirement {source_artifact} and persist listed knowledge",
        "status": "confirmed",
        "confirmed_by": confirmed_by,
        "confirmed_at": confirmed_at,
    }
    confirmations = list(state.get("confirmations", []))
    for index, current in enumerate(confirmations):
        if current.get("id") == confirmation["id"]:
            confirmations[index] = confirmation
            break
    else:
        confirmations.append(confirmation)
    state["confirmations"] = confirmations
    updated_state = (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    created: list[Path] = []
    originals: dict[Path, bytes | None] = {}
    try:
        original_index = index_path.read_bytes()
        index = original_index.decode("utf-8")
        if heading not in index:
            index = index.rstrip() + f"\n\n{heading}\n"
        domain_indexes: dict[Path, str] = {}
        for proposal, target, _document, _revise, page_title in planned:
            link = Path(os.path.relpath(target, start=index_path.parent)).as_posix()
            entry = f"- [{page_title}]({link})"
            if entry not in index:
                index += f"\n{entry}"
            domain_index = target.parent / "_index.md"
            if domain_index == index_path or not domain_index.is_file():
                continue
            if domain_index not in domain_indexes:
                domain_indexes[domain_index] = domain_index.read_text(encoding="utf-8")
            body = domain_indexes[domain_index]
            if target.name not in body and target.stem not in body:
                domain_indexes[domain_index] = _add_domain_row(
                    body, page_title, target.name, confirmed_at[:10]
                )
        for _proposal, target, document, revise, _title in planned:
            target.parent.mkdir(parents=True, exist_ok=True)
            if revise:
                originals[target] = target.read_bytes()
                _archive_page(knowledge_root, target, preserve=originals[target], at=confirmed_at)
                target.write_text(document, encoding="utf-8")
            else:
                with target.open("x", encoding="utf-8") as file:
                    created.append(target)
                    file.write(document)
        originals[index_path] = original_index
        _replace_file(index_path, (index.rstrip() + "\n").encode("utf-8"))
        for domain_index, body in domain_indexes.items():
            original = domain_index.read_bytes()
            updated = body.encode("utf-8")
            if updated != original:
                originals[domain_index] = original
                _replace_file(domain_index, updated)
        backlinks = knowledge_root / BACKLINKS_FILENAME
        originals[backlinks] = backlinks.read_bytes() if backlinks.exists() else None
        generate_backlinks(root=repository_root, knowledge_root=knowledge_root)
        _replace_file(state_path, updated_state)
    except (OSError, UnicodeError, KnowledgeError) as exc:
        rollback_errors = []
        for path, original in reversed(list(originals.items())):
            try:
                if original is None:
                    path.unlink(missing_ok=True)
                else:
                    _replace_file(path, original)
            except OSError as rollback_error:
                rollback_errors.append(str(rollback_error))
        for target in reversed(created):
            try:
                target.unlink(missing_ok=True)
            except OSError as rollback_error:
                rollback_errors.append(str(rollback_error))
        detail = f"; rollback failed: {'; '.join(rollback_errors)}" if rollback_errors else ""
        raise KnowledgeError(f"cannot confirm knowledge: {exc}{detail}") from exc
    return written
