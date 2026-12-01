from __future__ import annotations

import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import yaml

from tools.bootstrap import init_project
from tools.automation_prepare import AutomationPrepareError, select_automation_inputs
from helpers import run_state_path, seed_automation_repository
from tools.cli import main
from tools.traceability_lint import lint_run_state_traceability
from tools.validate_artifact import validate_artifact_file


def write_ready_artifact(
    root: Path,
    artifact_id: str,
    artifact_type: str,
    content: str,
    *,
    status: str = "ready",
    source_artifacts: tuple[str, ...] = (),
) -> None:
    content_path = root / "outputs/iot-ops/features/login" / f"{artifact_type}.md"
    content_path.parent.mkdir(parents=True, exist_ok=True)
    content_path.write_text(content, encoding="utf-8")
    manifest = root / "outputs/iot-ops/runs/source-inputs/artifacts" / f"{artifact_id}.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "id": artifact_id,
                "type": artifact_type,
                "project_id": "iot-ops",
                "scope_id": "login",
                "tracks": ["default"],
                "status": status,
                "revision": 1,
                "content_path": content_path.relative_to(root).as_posix(),
                "source_artifacts": list(source_artifacts),
                "evidence": [],
                "validation": {"status": "passed"},
            }
        ),
        encoding="utf-8",
    )


def write_inputs(
    root: Path,
    level: str = "A0",
    target: str = "api",
    destination: str = "iot-ops-api-test",
    classification_status: str = "ready",
) -> None:
    template = (root / "templates/artifacts/automation-classification.md.tmpl").read_text(
        encoding="utf-8"
    )
    completed = re.sub(r"<[^>\n]+>", "completed", template)
    completed = completed.replace(
        "| completed | completed | completed | completed | completed | completed | completed | completed | completed |",
        f"| TC-001 | {level} | {target} | HTTP 200 | none | none | none | API contract | {destination} |",
    )
    write_ready_artifact(
        root,
        "AUTO-CLASS-001",
        "automation_classification",
        completed + "\nCompleted artifact content.\n",
        status=classification_status,
        source_artifacts=("TC-SUITE-001@1",),
    )
    write_ready_artifact(
        root,
        "TC-SUITE-001",
        "test_cases",
        "# Test Cases\n\n### TC-001：Health check\n",
    )


def prepare_arguments(root: Path, automation_target: str = "api") -> list[str]:
    arguments = [
        "prepare-automation",
        "--root",
        str(root),
        "--project",
        "config/iot-ops.yaml",
        "--classification-artifact",
        "AUTO-CLASS-001",
        "--test-cases-artifact",
        "TC-SUITE-001",
        "--implementation-artifact",
        "AUTO-IMPL-001",
        "--run-id",
        "automation-login",
        "--no-install",
    ]
    if automation_target != "api":
        arguments.extend(["--automation-target", automation_target])
    return arguments


class AutomationPrepareTests(unittest.TestCase):
    def test_prepare_checks_declared_suite_and_selected_case_ids(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root, project_id="iot-ops", name="IoT Ops", tracks=["default"],
                default_track="default",
            )
            seed_automation_repository(root, "iot-ops")
            write_inputs(root)
            profile = yaml.safe_load((root / result.profile_path).read_text(encoding="utf-8"))
            registry = root / "outputs/iot-ops/runs/source-inputs/artifacts"
            suite = json.loads((registry / "TC-SUITE-001.json").read_text(encoding="utf-8"))
            other = {**suite, "id": "TC-SUITE-OTHER"}
            (registry / "TC-SUITE-OTHER.json").write_text(json.dumps(other), encoding="utf-8")
            classification_path = registry / "AUTO-CLASS-001.json"
            classification = json.loads(classification_path.read_text(encoding="utf-8"))
            selection = dict(root=root, profile=profile, classification_artifact_id="AUTO-CLASS-001", test_cases_artifact_id="TC-SUITE-001")

            classification["source_artifacts"] = ["TC-SUITE-OTHER@1"]
            classification_path.write_text(json.dumps(classification), encoding="utf-8")
            with self.assertRaisesRegex(AutomationPrepareError, "classification refers to TC-SUITE-OTHER@1"):
                select_automation_inputs(**selection)

            classification["source_artifacts"] = []
            classification_path.write_text(json.dumps(classification), encoding="utf-8")
            with self.assertRaisesRegex(AutomationPrepareError, "classification has no source test case suite"):
                select_automation_inputs(**selection)

            classification["source_artifacts"] = ["TC-SUITE-001@1"]
            classification_path.write_text(json.dumps(classification), encoding="utf-8")
            (root / suite["content_path"]).write_text("### TC-002：另一条用例\n", encoding="utf-8")
            with self.assertRaisesRegex(AutomationPrepareError, "classified cases are missing.*TC-001"):
                select_automation_inputs(**selection)
            self.assertFalse((root / "outputs/iot-ops/repositories/automation/iot-ops-api-test").exists())

    def test_prepare_creates_web_consumer_with_selected_provider(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="iot-ops",
                name="IoT Ops",
                tracks=["default"],
                default_track="default",
            )
            profile_path = root / result.profile_path
            profile = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
            profile["repositories"]["automation"] = [
                {
                    "id": "iot-ops-web-test",
                    "path": "repositories/automation/iot-ops-web-test",
                    "capabilities": ["web"],
                }
            ]
            profile["integrations"] = {
                "web_automation": {
                    "skill": "pytest-playwright-web",
                    "config": {
                        "runtime_url": "https://github.com/phoenine/rigor-test.git",
                        "runtime_revision": "v0.2.0",
                    },
                }
            }
            profile_path.write_text(
                yaml.safe_dump(profile, sort_keys=False), encoding="utf-8"
            )
            write_inputs(
                root,
                target="web",
                destination="iot-ops-web-test",
            )

            output = io.StringIO()
            with redirect_stdout(output):
                status = main(prepare_arguments(root, "web"))

            self.assertEqual(status, 0, output.getvalue())
            destination = root / "repositories/automation/iot-ops-web-test"
            self.assertTrue((destination / "pyproject.toml").is_file())
            self.assertTrue((destination / "pages/__init__.py").is_file())
            self.assertIn("OK automation project created", output.getvalue())
            implementation = (
                root / "outputs/iot-ops/features/login/automation-implementation.md"
            ).read_text(encoding="utf-8")
            self.assertIn("自动化类型：web", implementation)
            self.assertIn("web case generation", implementation)

    def test_prepare_creates_consumer_from_classification_and_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_project(
                root=root,
                project_id="iot-ops",
                name="IoT Ops",
                tracks=["default"],
                default_track="default",
            )
            seed_automation_repository(root, "iot-ops")
            write_inputs(root)

            output = io.StringIO()
            with redirect_stdout(output):
                status = main(prepare_arguments(root))

            self.assertEqual(status, 0, output.getvalue())
            destination = root / "outputs/iot-ops/repositories/automation/iot-ops-api-test"
            self.assertTrue((destination / "pyproject.toml").is_file())
            self.assertIn("OK automation project created", output.getvalue())
            implementation = root / "outputs/iot-ops/features/login/automation-implementation.md"
            self.assertTrue(implementation.is_file())
            self.assertIn(
                "case generation pending", implementation.read_text(encoding="utf-8")
            )
            self.assertEqual(
                validate_artifact_file(
                    implementation,
                    expected_artifact_type="automation_implementation",
                ),
                [],
            )
            self.assertTrue(
                run_state_path(root, "automation-login").parent.joinpath("artifacts/AUTO-IMPL-001.json").is_file()
            )
            state = json.loads(
                run_state_path(root, "automation-login").read_text(encoding="utf-8")
            )
            self.assertEqual(
                {artifact["id"] for artifact in state["artifacts"]},
                {"AUTO-CLASS-001", "TC-SUITE-001", "AUTO-IMPL-001"},
            )
            self.assertEqual(lint_run_state_traceability(state, repo_root=root), [])
            self.assertIn("CASES TC-001", output.getvalue())

    def test_prepare_uses_provider_arguments_for_custom_integration_id(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="iot-ops",
                name="IoT Ops",
                tracks=["default"],
                default_track="default",
            )
            seed_automation_repository(root, "iot-ops")
            profile_path = root / result.profile_path
            profile = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
            profile["integrations"]["custom_api"] = profile["integrations"].pop(
                "api_automation"
            )
            profile_path.write_text(
                yaml.safe_dump(profile, sort_keys=False), encoding="utf-8"
            )
            write_inputs(root)

            output = io.StringIO()
            with redirect_stdout(output):
                status = main(prepare_arguments(root))

            self.assertEqual(status, 0, output.getvalue())
            self.assertTrue(
                (root / "outputs/iot-ops/repositories/automation/iot-ops-api-test/pyproject.toml").is_file()
            )

    def test_prepare_skips_manual_only_classification(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_project(
                root=root,
                project_id="iot-ops",
                name="IoT Ops",
                tracks=["default"],
                default_track="default",
            )
            seed_automation_repository(root, "iot-ops")
            write_inputs(root, level="M0", target="manual_only", destination="none")
            output = io.StringIO()
            with redirect_stdout(output):
                status = main(prepare_arguments(root))
            self.assertEqual(status, 0)
            self.assertIn("SKIPPED", output.getvalue())
            self.assertFalse((root / "outputs/iot-ops/repositories/automation/iot-ops-api-test").exists())
            state = json.loads(
                run_state_path(root, "automation-login").read_text(encoding="utf-8")
            )
            self.assertTrue(any(note.startswith("optional_skip:") for note in state["notes"]))

    def test_prepare_is_idempotent_for_matching_consumer(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_project(
                root=root,
                project_id="iot-ops",
                name="IoT Ops",
                tracks=["default"],
                default_track="default",
            )
            seed_automation_repository(root, "iot-ops")
            write_inputs(root)
            arguments = prepare_arguments(root)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(arguments), 0)
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(arguments), 0)
            self.assertIn("OK automation project reused", output.getvalue())
            self.assertIn("OK automation implementation reused", output.getvalue())

    def test_prepare_rejects_unready_classification(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_project(
                root=root,
                project_id="iot-ops",
                name="IoT Ops",
                tracks=["default"],
                default_track="default",
            )
            seed_automation_repository(root, "iot-ops")
            write_inputs(root, classification_status="draft")
            output = io.StringIO()
            with redirect_stdout(output):
                status = main(prepare_arguments(root))
            self.assertEqual(status, 1)
            self.assertIn("classification artifact must be ready", output.getvalue())
            self.assertFalse((root / "outputs/iot-ops/repositories/automation/iot-ops-api-test").exists())

    def test_prepare_rejects_destination_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            init_project(
                root=root,
                project_id="iot-ops",
                name="IoT Ops",
                tracks=["default"],
                default_track="default",
            )
            seed_automation_repository(root, "iot-ops")
            write_inputs(root, destination="another-api-test")
            output = io.StringIO()
            with redirect_stdout(output):
                status = main(prepare_arguments(root))
            self.assertEqual(status, 1)
            self.assertIn("destination must be iot-ops-api-test", output.getvalue())
            self.assertFalse((root / "outputs/iot-ops/repositories/automation/iot-ops-api-test").exists())


class ClassificationRowShapeTests(unittest.TestCase):
    def test_short_row_is_an_error_not_a_silent_skip(self) -> None:
        from tools.automation_prepare import _classification_rows

        text = "| TC-001 | A1 | api |\n"
        with self.assertRaises(AutomationPrepareError) as context:
            _classification_rows(text)
        self.assertIn("TC-001 has 3 cells", str(context.exception))


if __name__ == "__main__":
    unittest.main()
