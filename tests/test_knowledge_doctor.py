from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from tools.doctor import run_doctor
from tools.knowledge import DEFAULT_KNOWLEDGE_IGNORE, generate_backlinks


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def make_project(root: Path) -> Path:
    for name in ("workflows", "skills", "templates"):
        shutil.copytree(REPOSITORY_ROOT / name, root / name)
    profile = {
        "schema_version": 1,
        "project": {
            "id": "sample-project",
            "name": "Sample Project",
            "tracks": ["default"],
            "default_track": "default",
        },
        "knowledge": {
            "root": "knowledge/sample-project",
            "template": "standard-product",
            "index": "knowledge/sample-project/_index.md",
        },
    }
    config = root / "config"
    config.mkdir()
    project_file = config / "project.yaml"
    project_file.write_text(
        yaml.safe_dump(profile, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return project_file


def write_index(root: Path, *, last_verified: str | None = "2026-09-01") -> Path:
    path = root / "knowledge/sample-project/_index.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    frontmatter = {
        "id": "sample-index",
        "title": "Sample",
        "type": "index",
        "domains": [],
        "sources": [],
        "related": [],
        "confidence": "confirmed",
    }
    if last_verified is not None:
        frontmatter["last_verified"] = last_verified
    path.write_text(
        "---\n"
        + yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).rstrip()
        + "\n---\n\n# Sample\n",
        encoding="utf-8",
    )
    return path


def write_domain_index(
    root: Path,
    *,
    domain: str = "order",
    pages: list[str] | None = None,
    last_verified: str | None = "2026-09-01",
    domains: list[str] | None = None,
) -> Path:
    path = root / f"knowledge/sample-project/domains/{domain}/_index.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    frontmatter = {
        "id": f"{domain}/index",
        "title": f"{domain} index",
        "type": "index",
        "domains": [domain] if domains is None else domains,
        "sources": [],
        "related": [],
        "confidence": "confirmed",
    }
    if last_verified is not None:
        frontmatter["last_verified"] = last_verified
    body = "# " + domain + "\n\n"
    for page in pages or []:
        body += f"- [{page}](./{page}.md)\n"
    path.write_text(
        "---\n"
        + yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).rstrip()
        + "\n---\n\n"
        + body,
        encoding="utf-8",
    )
    return path


def write_page(
    root: Path,
    relative: str,
    *,
    page_id: str,
    type_: str = "business_rule",
    domains: list[str] | None = None,
    sources: list[dict[str, str]] | None = None,
    related: list[dict[str, str]] | None = None,
    last_verified: str | None = "2026-09-01",
) -> Path:
    frontmatter: dict = {
        "id": page_id,
        "title": page_id.replace("-", " ").title(),
        "type": type_,
        "domains": ["order"] if domains is None else domains,
        "sources": (
            [{"type": "document", "path": "docs/order.md", "revision": "abc123"}]
            if sources is None
            else sources
        ),
        "related": related or [],
    }
    if last_verified is not None:
        frontmatter["last_verified"] = last_verified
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


class DoctorKnowledgeTests(unittest.TestCase):
    def test_cold_start_empty_directory_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            (root / "knowledge/sample-project").mkdir(parents=True)
            report = run_doctor(project_file, root)
            self.assertEqual(report.errors, [])
            self.assertIn(
                "knowledge directory empty or absent knowledge/sample-project",
                report.checks,
            )

    def test_cold_start_index_only_and_non_body_files_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            knowledge = root / "knowledge/sample-project"
            write_index(root, last_verified=None)
            (knowledge / "README.md").write_text("# Knowledge\n", encoding="utf-8")
            (knowledge / "_gaps.md").write_text("# Gaps\n", encoding="utf-8")
            (knowledge / "_page-template.md").write_text(
                "# {{title}}\n", encoding="utf-8"
            )
            (knowledge / "_sources.yaml").write_text(
                "schema_version: 1\nproject_id: sample-project\nsources: []\n",
                encoding="utf-8",
            )
            report = run_doctor(project_file, root)
            self.assertEqual(report.errors, [])
            self.assertIn("knowledge pages none (index only)", report.checks)

    def test_doctor_reports_aggregated_page_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_page(root, "knowledge/sample-project/valid.md", page_id="valid")
            write_page(
                root,
                "knowledge/sample-project/business-rules/empty-sources.md",
                page_id="empty-sources",
                sources=[],
            )
            write_page(
                root,
                "knowledge/sample-project/business-rules/bad-relation.md",
                page_id="bad-relation",
                related=[{"path": "order", "relation": "participates_in"}],
            )
            write_page(
                root,
                "knowledge/sample-project/terms/no-verified.md",
                page_id="no-verified",
                last_verified=None,
            )
            generate_backlinks(
                root=root, knowledge_root="knowledge/sample-project"
            )

            report = run_doctor(project_file, root)
            summaries = [
                error for error in report.errors if error.startswith("knowledge pages:")
            ]
            self.assertEqual(len(summaries), 1, report.errors)
            self.assertIn("4 file(s) scanned", summaries[0])
            self.assertIn("4 validated", summaries[0])
            self.assertIn("3 error(s)", summaries[0])
            self.assertIn("last_verified=1", summaries[0])
            self.assertIn("relation=1", summaries[0])
            self.assertIn("source=1", summaries[0])
            samples = [
                error for error in report.errors if error.startswith("knowledge page:")
            ]
            self.assertEqual(len(samples), 3, report.errors)
            self.assertTrue(
                any("bad-relation.md" in sample and "related.0.relation" in sample for sample in samples),
                samples,
            )
            self.assertTrue(
                any("empty-sources.md" in sample and "sources: []" in sample for sample in samples),
                samples,
            )
            self.assertTrue(
                any("no-verified.md" in sample and "'last_verified'" in sample for sample in samples),
                samples,
            )

    def test_doctor_reports_missing_backlinks_with_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_page(root, "knowledge/sample-project/domain/a.md", page_id="a")

            report = run_doctor(project_file, root)
            self.assertIn(
                "knowledge backlinks missing: knowledge/sample-project/backlinks.md; "
                "generate with: python -m tools.knowledge backlinks --root . "
                "--knowledge-root knowledge/sample-project",
                report.errors,
            )

    def test_doctor_reports_stale_backlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_page(root, "knowledge/sample-project/domain/a.md", page_id="a")
            write_page(
                root,
                "knowledge/sample-project/domain/b.md",
                page_id="b",
                related=[{"path": "domain/a.md", "relation": "depends_on"}],
            )
            generate_backlinks(
                root=root, knowledge_root="knowledge/sample-project"
            )
            write_page(
                root,
                "knowledge/sample-project/domain/c.md",
                page_id="c",
                related=[{"path": "domain/a.md", "relation": "depends_on"}],
            )

            report = run_doctor(project_file, root)
            self.assertIn(
                "knowledge backlinks out of date: knowledge/sample-project/backlinks.md; "
                "regenerate with: python -m tools.knowledge backlinks --root . "
                "--knowledge-root knowledge/sample-project",
                report.errors,
            )

    def test_doctor_accepts_consistent_backlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_page(
                root,
                "knowledge/sample-project/scenarios/place-order.md",
                page_id="place-order",
                type_="scenario",
            )
            write_page(
                root,
                "knowledge/sample-project/business-rules/order-status.md",
                page_id="order-status",
                related=[
                    {
                        "path": "scenarios/place-order.md",
                        "relation": "depends_on",
                    }
                ],
            )
            generate_backlinks(
                root=root, knowledge_root="knowledge/sample-project"
            )

            report = run_doctor(project_file, root)
            self.assertEqual(report.errors, [])
            self.assertIn(
                "knowledge backlinks knowledge/sample-project/backlinks.md",
                report.checks,
            )
            self.assertTrue(
                any(
                    check.startswith("knowledge pages: 2 file(s) scanned, 2 validated, 0 error(s)")
                    for check in report.checks
                ),
                report.checks,
            )

    def test_unparseable_yaml_date_is_reported_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project_file = make_project(root)
            write_index(root)
            broken = root / "knowledge/sample-project/broken.md"
            broken.write_text(
                "---\nid: broken\ntitle: Broken\ntype: business_rule\n"
                "domains: [order]\nlast_verified: 2026-13-01\n---\n\n# Broken\n",
                encoding="utf-8",
            )
            report = run_doctor(project_file, root)
            self.assertFalse(report.ok, report.errors)
            self.assertTrue(
                any("month must be in 1..12" in error for error in report.errors),
                report.errors,
            )

    def test_custom_ignore_excludes_generated_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_page(root, "knowledge/sample-project/domain/a.md", page_id="a")
            generated = root / "knowledge/sample-project/generated/notes.md"
            generated.parent.mkdir(parents=True)
            generated.write_text("# generated, no frontmatter\n", encoding="utf-8")
            generate_backlinks(
                root=root, knowledge_root="knowledge/sample-project"
            )

            report = run_doctor(project_file, root)
            self.assertTrue(
                any("generated/notes.md" in error for error in report.errors),
                report.errors,
            )

            report = run_doctor(
                project_file,
                root,
                knowledge_ignore=DEFAULT_KNOWLEDGE_IGNORE + ("generated",),
            )
            self.assertEqual(report.errors, [])

    def test_l1_index_with_empty_sources_and_one_body_page_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_page(
                root,
                "knowledge/sample-project/domain/order-status.md",
                page_id="order-status",
            )
            generate_backlinks(
                root=root, knowledge_root="knowledge/sample-project"
            )

            report = run_doctor(project_file, root)
            self.assertEqual(report.errors, [])
            self.assertIn(
                "knowledge index knowledge/sample-project/_index.md",
                report.checks,
            )

    def test_l2_domain_index_missing_last_verified_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_domain_index(root, last_verified=None)
            write_page(
                root,
                "knowledge/sample-project/domains/order/order-status.md",
                page_id="order-status",
            )
            generate_backlinks(
                root=root, knowledge_root="knowledge/sample-project"
            )

            report = run_doctor(project_file, root)
            self.assertTrue(
                any(
                    "domains/order/_index.md" in error
                    and "index page requires 'last_verified'" in error
                    for error in report.errors
                ),
                report.errors,
            )

    def test_l2_domain_index_must_list_body_pages(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_domain_index(root, pages=[])
            write_page(
                root,
                "knowledge/sample-project/domains/order/order-status.md",
                page_id="order-status",
            )
            generate_backlinks(
                root=root, knowledge_root="knowledge/sample-project"
            )

            report = run_doctor(project_file, root)
            self.assertTrue(
                any(
                    "domains/order/_index.md" in error
                    and "does not list body page 'order-status.md'" in error
                    for error in report.errors
                ),
                report.errors,
            )

    def test_l2_domain_index_with_listed_page_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_domain_index(root, pages=["order-status"])
            write_page(
                root,
                "knowledge/sample-project/domains/order/order-status.md",
                page_id="order-status",
            )
            generate_backlinks(
                root=root, knowledge_root="knowledge/sample-project"
            )

            report = run_doctor(project_file, root)
            self.assertEqual(report.errors, [])
            self.assertTrue(
                any(
                    check.startswith(
                        "knowledge pages: 2 file(s) scanned, 2 validated, 0 error(s)"
                    )
                    for check in report.checks
                ),
                report.checks,
            )

    def test_l2_domain_index_must_declare_its_domain(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root)
            write_domain_index(
                root, pages=["order-status"], domains=["billing"]
            )
            write_page(
                root,
                "knowledge/sample-project/domains/order/order-status.md",
                page_id="order-status",
            )
            generate_backlinks(
                root=root, knowledge_root="knowledge/sample-project"
            )

            report = run_doctor(project_file, root)
            self.assertTrue(
                any(
                    "domains/order/_index.md" in error
                    and "must declare 'order' in domains" in error
                    for error in report.errors
                ),
                report.errors,
            )

    def test_cold_start_l2_skeleton_without_last_verified_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_file = make_project(root)
            write_index(root, last_verified=None)
            write_domain_index(root, last_verified=None)

            report = run_doctor(project_file, root)
            self.assertEqual(report.errors, [])
            self.assertIn("knowledge pages none (index only)", report.checks)



if __name__ == "__main__":
    unittest.main()
