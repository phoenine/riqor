from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from tools.contracts import validate_schema
from tools.knowledge import (
    DEFAULT_KNOWLEDGE_IGNORE,
    LEGACY_RELATION_MAP,
    RELATION_KINDS,
    _knowledge_domain,
    validate_knowledge_page,
    validate_knowledge_pages,
)


def page(**overrides):
    value = {
        "id": "order-status",
        "title": "Order status",
        "type": "business_rule",
        "domains": ["order"],
        "sources": [
            {
                "type": "document",
                "path": "docs/order.md",
                "revision": "abc123",
            }
        ],
        "confidence": "confirmed",
        "last_verified": "2026-09-01",
    }
    value.update(overrides)
    return value


def write_page(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class KnowledgeSchemaTests(unittest.TestCase):
    def test_valid_page_passes_schema(self):
        self.assertEqual(validate_schema(page(), "knowledge-page"), [])

    def test_empty_sources_rejected(self):
        errors = validate_schema(page(sources=[]), "knowledge-page")
        self.assertIn("sources: [] should be non-empty", errors)

    def test_missing_revision_rejected(self):
        errors = validate_schema(
            page(sources=[{"type": "document", "path": "docs/order.md"}]),
            "knowledge-page",
        )
        self.assertIn("sources.0: 'revision' is a required property", errors)

    def test_source_without_locator_rejected(self):
        errors = validate_schema(
            page(sources=[{"type": "document", "revision": "abc123"}]),
            "knowledge-page",
        )
        self.assertTrue(any("sources.0" in error for error in errors), errors)

    def test_legacy_reference_rejected(self):
        errors = validate_schema(
            page(
                sources=[
                    {
                        "type": "user_confirmation",
                        "reference": "requirement-001",
                        "revision": "abc123",
                    }
                ]
            ),
            "knowledge-page",
        )
        self.assertTrue(
            any("Additional properties" in error for error in errors), errors
        )

    def test_unknown_relation_rejected(self):
        errors = validate_schema(
            page(related=[{"path": "order", "relation": "participates_in"}]),
            "knowledge-page",
        )
        self.assertIn(
            "related.0.relation: 'participates_in' is not one of "
            "['belongs_to', 'depends_on']",
            errors,
        )

    def test_domains_and_last_verified_required(self):
        value = page()
        del value["domains"]
        del value["last_verified"]
        errors = validate_schema(value, "knowledge-page")
        self.assertIn("$: 'domains' is a required property", errors)
        self.assertIn("$: 'last_verified' is a required property", errors)

    def test_empty_domains_rejected(self):
        errors = validate_schema(page(domains=[]), "knowledge-page")
        self.assertIn("domains: [] should be non-empty", errors)

    def test_index_page_is_exempt_from_body_requirements(self):
        index = {
            "id": "sample-index",
            "title": "Sample",
            "type": "index",
            "domains": [],
            "sources": [],
            "related": [],
            "confidence": "confirmed",
        }
        self.assertEqual(validate_schema(index, "knowledge-page"), [])

    def test_scenario_type_is_supported(self):
        self.assertEqual(validate_schema(page(type="scenario"), "knowledge-page"), [])

    def test_legacy_relation_map_covers_eight_terms(self):
        self.assertEqual(
            set(LEGACY_RELATION_MAP),
            {
                "term",
                "view",
                "spec",
                "scenario",
                "related",
                "architecture",
                "flow",
                "runtime",
            },
        )
        self.assertTrue(set(LEGACY_RELATION_MAP.values()) <= set(RELATION_KINDS))


class KnowledgePageDiagnosticsTests(unittest.TestCase):
    def test_missing_revision_has_actionable_message(self):
        errors = validate_knowledge_page(
            page(sources=[{"type": "document", "path": "docs/order.md"}])
        )
        self.assertIn(
            "sources.0: missing revision; record commit sha, wiki version, or file hash",
            errors,
        )
        self.assertFalse(
            any("'revision' is a required property" in error for error in errors)
        )

    def test_missing_locator_has_actionable_message(self):
        errors = validate_knowledge_page(
            page(sources=[{"type": "document", "revision": "abc123"}])
        )
        self.assertIn(
            "sources.0: missing verifiable locator; provide one of locator, url, or "
            "path (legacy reference is not accepted)",
            errors,
        )

    def test_legacy_reference_has_actionable_message(self):
        errors = validate_knowledge_page(
            page(
                sources=[
                    {
                        "type": "user_confirmation",
                        "reference": "requirement-001",
                        "revision": "abc123",
                    }
                ]
            )
        )
        self.assertIn(
            "sources.0.reference: legacy field reference is not supported; "
            "use locator, url, or path",
            errors,
        )

    def test_unknown_relation_points_to_mapping_table(self):
        errors = validate_knowledge_page(
            page(related=[{"path": "order", "relation": "participates_in"}])
        )
        self.assertIn(
            "related.0.relation: unknown relation 'participates_in'; use belongs_to "
            "or depends_on (legacy mapping: schemas/knowledge-page.schema.json)",
            errors,
        )

    def test_belongs_to_page_path_is_rejected(self):
        errors = validate_knowledge_page(
            page(
                related=[
                    {
                        "path": "knowledge/order/order-status.md",
                        "relation": "belongs_to",
                    }
                ]
            )
        )
        self.assertIn(
            "related.0.path: belongs_to must name a domain, not a page path; "
            "use depends_on for page dependencies",
            errors,
        )

    def test_unquoted_yaml_date_gets_actionable_message(self):
        errors = validate_knowledge_page(page(last_verified=date(2026, 9, 1)))
        self.assertTrue(
            any("quote it as 'YYYY-MM-DD'" in error for error in errors), errors
        )
        self.assertFalse(
            any("is not of type 'string'" in error for error in errors), errors
        )

    def test_invalid_last_verified_date(self):
        errors = validate_knowledge_page(page(last_verified="2026-13-01"))
        self.assertIn(
            "last_verified: '2026-13-01' is not a 'date' (expected YYYY-MM-DD)",
            errors,
        )

    def test_depends_on_missing_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "knowledge").mkdir()
            errors = validate_knowledge_page(
                page(related=[{"path": "missing.md", "relation": "depends_on"}]),
                root=root,
                knowledge_root="knowledge",
            )
            self.assertIn(
                "related.0.path: depends_on target does not exist: missing.md "
                "(resolved against repository root or knowledge root)",
                errors,
            )

    def test_depends_on_unsafe_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "knowledge").mkdir()
            errors = validate_knowledge_page(
                page(related=[{"path": "../outside.md", "relation": "depends_on"}]),
                root=root,
                knowledge_root="knowledge",
            )
            self.assertIn(
                "related.0.path: path must be repository-relative or "
                "knowledge-root-relative without '..': ../outside.md",
                errors,
            )

    def test_depends_on_existing_target_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_page(root, "knowledge/order-status.md", "---\nid: target\n---\n")
            errors = validate_knowledge_page(
                page(related=[{"path": "order-status.md", "relation": "depends_on"}]),
                root=root,
                knowledge_root="knowledge",
            )
            self.assertEqual(errors, [])

    def test_default_ignore_excludes_non_body_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            knowledge = root / "knowledge"
            write_page(root, "knowledge/_index.md", "---\nid: index\ntitle: I\ntype: index\n---\n")
            write_page(root, "knowledge/README.md", "# no frontmatter\n")
            write_page(root, "knowledge/_page-template.md", "# template\n")
            write_page(root, "knowledge/_gaps.md", "# gaps\n")
            write_page(root, "knowledge/notes.md", "---\nid: notes\n---\n")
            report = validate_knowledge_pages(
                root=root, knowledge_root=knowledge, ignore=DEFAULT_KNOWLEDGE_IGNORE
            )
            self.assertEqual(report.scanned, 1)
            self.assertEqual(report.validated, 1)
            self.assertEqual(report.skipped, 4)
            self.assertEqual({issue.path for issue in report.issues}, {"knowledge/notes.md"})

    def test_domain_is_inferred_from_domains_prefix(self):
        self.assertEqual(
            _knowledge_domain("sample-project", Path("domains/demo/example.md")),
            "demo",
        )
        self.assertEqual(
            _knowledge_domain("sample-project", Path("business-rules/tax.md")),
            "business-rules",
        )
        self.assertEqual(
            _knowledge_domain("sample-project", Path("tax.md")),
            "sample-project",
        )



if __name__ == "__main__":
    unittest.main()
