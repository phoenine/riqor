from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

import yaml

from tools.knowledge import (
    BACKLINKS_HEADER,
    check_backlinks,
    generate_backlinks,
    render_backlinks,
    stale_pages,
)


def write_page(
    root: Path,
    relative: str,
    *,
    page_id: str,
    related: list[dict[str, str]] | None = None,
    last_verified: str = "2026-09-01",
) -> Path:
    frontmatter = {
        "id": page_id,
        "title": page_id.replace("-", " ").title(),
        "type": "scenario",
        "domains": ["order"],
        "sources": [
            {"type": "document", "path": "docs/order.md", "revision": "abc123"}
        ],
        "related": related or [],
        "last_verified": last_verified,
    }
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n"
        + yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).rstrip()
        + "\n---\n\n# "
        + frontmatter["title"]
        + "\n",
        encoding="utf-8",
    )
    return path


def write_index(root: Path) -> Path:
    path = root / "knowledge/sample/_index.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\nid: sample-index\ntitle: Sample\ntype: index\n"
        "domains: []\nsources: []\nrelated: []\n---\n\n# Sample\n",
        encoding="utf-8",
    )
    return path


class BacklinksGenerationTests(unittest.TestCase):
    def test_generate_backlinks_is_sorted_and_idempotent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root)
            write_page(root, "knowledge/sample/a.md", page_id="a")
            write_page(
                root,
                "knowledge/sample/b.md",
                page_id="b",
                related=[{"path": "a.md", "relation": "depends_on"}],
            )
            write_page(
                root,
                "knowledge/sample/c.md",
                page_id="c",
                related=[{"path": "a.md", "relation": "depends_on"}],
            )
            write_page(
                root,
                "knowledge/sample/d.md",
                page_id="d",
                related=[{"path": "b.md", "relation": "depends_on"}],
            )

            output = generate_backlinks(root=root, knowledge_root="knowledge/sample")
            content = output.read_text(encoding="utf-8")
            self.assertTrue(content.startswith(BACKLINKS_HEADER + "\n"))
            first = content.index("## knowledge/sample/a.md")
            second = content.index("## knowledge/sample/b.md")
            self.assertLess(first, second)
            a_section = content[first:second]
            self.assertLess(a_section.index("- knowledge/sample/b.md"), a_section.index("- knowledge/sample/c.md"))
            self.assertNotIn("- knowledge/sample/d.md", a_section)

            bytes_before = output.read_bytes()
            generate_backlinks(root=root, knowledge_root="knowledge/sample")
            self.assertEqual(output.read_bytes(), bytes_before)

    def test_check_backlinks_missing_then_stale(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root)
            write_page(root, "knowledge/sample/a.md", page_id="a")
            write_page(
                root,
                "knowledge/sample/b.md",
                page_id="b",
                related=[{"path": "a.md", "relation": "depends_on"}],
            )

            report = check_backlinks(root=root, knowledge_root="knowledge/sample")
            self.assertTrue(report.required)
            self.assertFalse(report.exists)
            self.assertFalse(report.ok)

            generate_backlinks(root=root, knowledge_root="knowledge/sample")
            report = check_backlinks(root=root, knowledge_root="knowledge/sample")
            self.assertTrue(report.matches)
            self.assertTrue(report.ok)

            write_page(
                root,
                "knowledge/sample/c.md",
                page_id="c",
                related=[{"path": "a.md", "relation": "depends_on"}],
            )
            report = check_backlinks(root=root, knowledge_root="knowledge/sample")
            self.assertTrue(report.exists)
            self.assertFalse(report.matches)
            self.assertEqual(report.detail, "out of date")

            generate_backlinks(root=root, knowledge_root="knowledge/sample")
            self.assertTrue(
                check_backlinks(
                    root=root, knowledge_root="knowledge/sample"
                ).matches
            )

    def test_backlinks_accept_repository_and_knowledge_relative_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root)
            write_page(root, "knowledge/sample/domain/a.md", page_id="a")
            write_page(
                root,
                "knowledge/sample/b.md",
                page_id="b",
                related=[
                    {
                        "path": "knowledge/sample/domain/a.md",
                        "relation": "depends_on",
                    }
                ],
            )
            write_page(
                root,
                "knowledge/sample/c.md",
                page_id="c",
                related=[{"path": "domain/a.md", "relation": "depends_on"}],
            )

            content = render_backlinks(
                root=root, knowledge_root="knowledge/sample"
            )
            self.assertIn("- knowledge/sample/b.md", content)
            self.assertIn("- knowledge/sample/c.md", content)
            self.assertIn("## knowledge/sample/domain/a.md", content)

    def test_missing_depends_on_target_is_not_in_backlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root)
            write_page(
                root,
                "knowledge/sample/b.md",
                page_id="b",
                related=[{"path": "missing.md", "relation": "depends_on"}],
            )
            content = render_backlinks(
                root=root, knowledge_root="knowledge/sample"
            )
            self.assertNotIn("## knowledge/sample/missing.md", content)
            self.assertIn("（当前没有被 `depends_on` 引用的知识页。）", content)

    def test_empty_library_backlinks_and_stale_run_without_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root)

            before = check_backlinks(root=root, knowledge_root="knowledge/sample")
            self.assertFalse(before.required)
            self.assertTrue(before.ok)

            output = generate_backlinks(
                root=root, knowledge_root="knowledge/sample"
            )
            self.assertTrue(output.is_file())
            content = output.read_text(encoding="utf-8")
            self.assertTrue(content.startswith(BACKLINKS_HEADER + "\n"))
            self.assertIn("（当前没有被 `depends_on` 引用的知识页。）", content)
            self.assertEqual(
                stale_pages(root=root, knowledge_root="knowledge/sample"), []
            )

            absent = root / "knowledge/absent"
            self.assertEqual(
                stale_pages(root=root, knowledge_root=absent), []
            )
            generated = generate_backlinks(root=root, knowledge_root=absent)
            self.assertTrue(generated.is_file())


class StalePageTests(unittest.TestCase):
    def test_stale_pages_reports_days_and_sorts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root)
            write_page(
                root,
                "knowledge/sample/b.md",
                page_id="b",
                last_verified="2026-08-01",
            )
            write_page(
                root,
                "knowledge/sample/a.md",
                page_id="a",
                last_verified="2026-01-01",
            )
            write_page(
                root,
                "knowledge/sample/c.md",
                page_id="c",
                last_verified="2026-11-20",
            )

            stale = stale_pages(
                root=root,
                knowledge_root="knowledge/sample",
                max_age_days=90,
                today=date(2026, 12, 1),
            )
            self.assertEqual(
                [item.path for item in stale],
                ["knowledge/sample/a.md", "knowledge/sample/b.md"],
            )
            self.assertEqual(stale[0].days, 334)
            self.assertEqual(stale[0].days_overdue, 244)
            self.assertEqual(stale[1].days, 122)
            self.assertEqual(stale[1].days_overdue, 32)
            self.assertIn("2026-01-01", stale[0].render())

    def test_stale_accepts_unquoted_yaml_date(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root)
            path = write_page(
                root,
                "knowledge/sample/a.md",
                page_id="a",
                last_verified="2026-01-01",
            )
            path.write_text(
                path.read_text(encoding="utf-8").replace(
                    "last_verified: '2026-01-01'", "last_verified: 2026-01-01"
                ),
                encoding="utf-8",
            )
            stale = stale_pages(
                root=root,
                knowledge_root="knowledge/sample",
                max_age_days=90,
                today=date(2026, 12, 1),
            )
            self.assertEqual([item.path for item in stale], ["knowledge/sample/a.md"])
            self.assertEqual(stale[0].last_verified, "2026-01-01")

    def test_threshold_is_configurable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_index(root)
            write_page(
                root,
                "knowledge/sample/a.md",
                page_id="a",
                last_verified="2026-11-20",
            )
            self.assertEqual(
                stale_pages(
                    root=root,
                    knowledge_root="knowledge/sample",
                    max_age_days=90,
                    today=date(2026, 12, 1),
                ),
                [],
            )
            self.assertEqual(
                len(
                    stale_pages(
                        root=root,
                        knowledge_root="knowledge/sample",
                        max_age_days=5,
                        today=date(2026, 12, 1),
                    )
                ),
                1,
            )


if __name__ == "__main__":
    unittest.main()
