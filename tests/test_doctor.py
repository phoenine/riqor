from __future__ import annotations

import unittest
from pathlib import Path

from tools.doctor import (
    DoctorReport,
    _check_automation_provider,
    _check_workspace_paths,
    run_doctor,
)


ROOT = Path(__file__).resolve().parents[1]


class DoctorTests(unittest.TestCase):
    def test_example_project_passes(self) -> None:
        report = run_doctor(ROOT / "config/project.example.yaml", ROOT)
        self.assertEqual(report.errors, [])
        self.assertIn("project shop-platform", report.checks)
        self.assertIn("capabilities 23", report.checks)
        self.assertIn("artifact templates 16", report.checks)

    def test_api_automation_rejects_moving_revision(self) -> None:
        profile = {
            "repositories": {
                "automation": [
                    {
                        "id": "shop-api-test",
                        "path": "repositories/automation/shop-api-test",
                        "capabilities": ["api"],
                    }
                ]
            },
            "integrations": {
                "api_automation": {
                    "skill": "pytest-yaml-api",
                    "config": {
                        "runtime_url": "https://github.com/phoenine/rigor-test.git",
                        "runtime_revision": "main",
                    },
                }
            },
        }
        report = DoctorReport()
        _check_automation_provider(profile, ROOT, report, "api")
        self.assertIn(
            "api automation: automation provider config runtime_revision must be an immutable tag or commit",
            report.errors,
        )

    def test_api_automation_reports_unprepared_repository_without_error(self) -> None:
        profile = {
            "repositories": {
                "automation": [
                    {
                        "id": "unprepared-api-test",
                        "path": "repositories/automation/unprepared-api-test",
                        "capabilities": ["api"],
                    }
                ]
            },
            "integrations": {
                "api_automation": {
                    "skill": "pytest-yaml-api",
                    "config": {
                        "runtime_url": "https://github.com/phoenine/rigor-test.git",
                        "runtime_revision": "957edc6672ef18d3c06fb5b34f3089fcf548640c",
                    },
                }
            },
        }
        report = DoctorReport()
        _check_automation_provider(profile, ROOT, report, "api")
        self.assertEqual(report.errors, [])
        self.assertIn(
            "api automation pending preparation repositories/automation/unprepared-api-test",
            report.checks,
        )

    def test_absolute_artifacts_root_is_rejected(self) -> None:
        profile = {
            "project": {"id": "demo"},
            "knowledge": {
                "root": "outputs/demo/knowledge",
                "index": "outputs/demo/knowledge/_index.md",
            },
            "artifacts": {"root": "/tmp/demo"},
        }
        report = DoctorReport()
        _check_workspace_paths(profile, report)
        self.assertIn(
            "artifacts.root must be a repository-relative path: /tmp/demo",
            report.errors,
        )

    def test_knowledge_index_must_live_under_its_root(self) -> None:
        profile = {
            "project": {"id": "demo"},
            "knowledge": {"root": "outputs/demo/knowledge", "index": "outputs/demo/notes.md"},
            "artifacts": {"root": "outputs"},
        }
        report = DoctorReport()
        _check_workspace_paths(profile, report)
        self.assertIn(
            "knowledge.index must live under knowledge.root: outputs/demo/notes.md "
            "is not under outputs/demo/knowledge",
            report.errors,
        )

    def test_workspace_check_names_the_derived_directory(self) -> None:
        profile = {
            "project": {"id": "demo"},
            "knowledge": {
                "root": "releases/2026-q4/demo/knowledge",
                "index": "releases/2026-q4/demo/knowledge/_index.md",
            },
            "artifacts": {"root": "releases/2026-q4"},
        }
        report = DoctorReport()
        _check_workspace_paths(profile, report)
        self.assertEqual(report.errors, [])
        self.assertIn("workspace releases/2026-q4/demo", report.checks)


if __name__ == "__main__":
    unittest.main()
