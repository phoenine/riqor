from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools.cli import main
from tools.inventory import load_inventory
from tools.lifecycle import prepare_run
from tools.planner import load_capabilities
from helpers import run_state_path
from test_artifacts import PROFILE as ARTIFACT_PROFILE, complete_sections, prepare_root, write_ready


ROOT = Path(__file__).resolve().parents[1]

PROFILE = """schema_version: 1
project:
  id: sample-project
  name: Sample
  tracks: [web, backend]
  default_track: backend
knowledge:
  root: knowledge/sample-project
  template: standard-product
  index: knowledge/sample-project/_index.md
artifacts:
  root: outputs/sample-project
"""

OTHER_PROFILE = PROFILE.replace("sample-project", "other-project").replace(
    "name: Sample", "name: Other"
)


class PlanRecordBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        import shutil

        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "workflows", self.root / "workflows")
        (self.root / "project.yaml").write_text(PROFILE, encoding="utf-8")
        (self.root / "other.yaml").write_text(OTHER_PROFILE, encoding="utf-8")
        capability = next(
            item
            for item in load_capabilities(ROOT, "bug-regression").records
            if item.capability_id == "bug-intake"
        )
        import json

        profile = {
            "schema_version": 1,
            "project": {
                "id": "sample-project",
                "name": "Sample",
                "tracks": ["web", "backend"],
                "default_track": "backend",
            },
            "knowledge": {
                "root": "knowledge/sample-project",
                "template": "standard-product",
                "index": "knowledge/sample-project/_index.md",
            },
            "artifacts": {"root": "outputs/sample-project"},
        }
        prepare_run(
            root=self.root,
            profile=profile,
            capability=capability,
            run_id="bug-run",
            tracks=["backend"],
        )
        self.state_path = run_state_path(self.root, "bug-run")
        self.before = self.state_path.read_bytes()
        del json

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def _plan(self, *extra: str) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            status = main(
                [
                    "plan",
                    "--root",
                    str(self.root),
                    "--project",
                    str(self.root / "project.yaml"),
                    "--scope",
                    "checkout",
                    "--goal",
                    "regression_report",
                    "--workflow",
                    "feature-quality",
                    "--run-id",
                    "bug-run",
                    *extra,
                ]
            )
        return status, output.getvalue()

    def test_gate_on_a_missing_run_names_the_run(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            status = main(
                [
                    "gate",
                    "--root",
                    str(self.root),
                    "--project",
                    str(self.root / "project.yaml"),
                    "--run-id",
                    "missing-run",
                ]
            )
        self.assertEqual(status, 1, output.getvalue())
        self.assertIn("BLOCKED run missing-run does not exist", output.getvalue())

    def test_gate_mark_ready_requires_an_artifact_id(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            status = main(
                [
                    "gate",
                    "--root",
                    str(self.root),
                    "--project",
                    str(self.root / "project.yaml"),
                    "--run-id",
                    "bug-run",
                    "--mark-ready",
                ]
            )
        self.assertEqual(status, 1, output.getvalue())
        self.assertIn("BLOCKED --mark-ready requires --artifact-id", output.getvalue())
        self.assertEqual(self.state_path.read_bytes(), self.before)

    def test_plan_for_another_workflow_is_blocked_and_state_is_unchanged(self) -> None:
        status, output = self._plan()
        self.assertEqual(status, 1, output)
        self.assertIn("BLOCKED", output)
        self.assertIn("follows workflow bug-regression, not feature-quality", output)
        self.assertNotIn("recorded plan", output)
        self.assertEqual(self.state_path.read_bytes(), self.before)

    def test_plan_from_another_project_is_blocked_and_state_is_unchanged(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            status = main(
                [
                    "plan",
                    "--root",
                    str(self.root),
                    "--project",
                    str(self.root / "other.yaml"),
                    "--scope",
                    "checkout",
                    "--goal",
                    "regression_report",
                    "--workflow",
                    "bug-regression",
                    "--run-id",
                    "bug-run",
                ]
            )
        self.assertEqual(status, 1, output.getvalue())
        self.assertIn("belongs to project sample-project, not other-project", output.getvalue())
        self.assertEqual(self.state_path.read_bytes(), self.before)

    def test_plan_for_a_missing_run_is_blocked_without_creating_it(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            status = main(
                [
                    "plan",
                    "--root",
                    str(self.root),
                    "--project",
                    str(self.root / "project.yaml"),
                    "--scope",
                    "checkout",
                    "--goal",
                    "regression_report",
                    "--workflow",
                    "bug-regression",
                    "--run-id",
                    "no-such-run",
                ]
            )
        self.assertEqual(status, 1, output.getvalue())
        self.assertIn("BLOCKED run no-such-run does not exist", output.getvalue())
        self.assertFalse((self.root / "runs/no-such-run").exists())


class PlanReuseTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        prepare_root(self.root)
        (self.root / "project.yaml").write_text(PROFILE, encoding="utf-8")
        self.project = ("--project", "project.yaml")
        self.workflow = ("--workflow", "feature-quality")
        self.source = write_ready(self.root, "PRD-001", "prd", "checkout")
        self.document = self.root / "outputs/sample-project/features/checkout/requirement-spec.md"

    def invoke(self, *args: str, status: int = 0) -> str:
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            result = main([*args, "--root", str(self.root)])
        self.assertEqual(result, status, stdout.getvalue())
        return stdout.getvalue()

    def intake(self, run_id: str) -> None:
        self.invoke("run", *self.project, *self.workflow, "--capability", "feature-intake", "--run-id", run_id)
        self.invoke(
            "record", "--run-id", run_id, "--knowledge-plan-status", "not_needed",
            "--note", "intake_input:fixture", "--note", "knowledge_not_applicable:fixture",
        )
        self.invoke("gate", *self.project, "--run-id", run_id)

    def plan(self, run_id: str, scope: str = "checkout", *, status: int = 0) -> str:
        return self.invoke(
            "plan", *self.project, *self.workflow, "--scope", scope,
            "--goal", "risk_analysis", "--run-id", run_id, status=status,
        )

    def test_run_rejects_an_expired_external_input_before_changing_phase(self) -> None:
        self.intake("planned")
        self.plan("planned")
        path = run_state_path(self.root, "planned")
        before = path.read_bytes()
        write_ready(self.root, "PRD-001", "prd", "checkout", revision=2)

        enter = (
            "run", *self.project, *self.workflow, "--capability", "requirement-specification",
            "--run-id", "planned",
        )
        self.assertIn("planned artifacts are no longer ready; replan: PRD-001@1", self.invoke(*enter, status=1))
        self.assertEqual(path.read_bytes(), before)
        self.plan("planned")
        self.invoke(*enter)

    def test_deep_configured_workspace_supports_normal_run_commands(self) -> None:
        config = self.root / "config"
        config.mkdir()
        profile = config / "sample-project.yaml"
        profile.write_text(
            PROFILE.replace("root: outputs/sample-project", "root: acceptance/2026/q4/team"),
            encoding="utf-8",
        )
        self.project = ("--project", "sample-project")
        self.intake("deep")
        source = self.root / "prd.md"
        source.write_text("# PRD\n", encoding="utf-8")
        self.invoke(
            "register", *self.project, "--scope", "checkout", "--artifact-id", "PRD-DEEP",
            "--type", "prd", "--content", str(source), "--ready",
        )
        self.plan("deep")
        self.invoke(
            "scaffold", *self.project, *self.workflow, "--capability", "requirement-specification",
            "--scope", "checkout", "--artifact-id", "REQ-DEEP", "--source-artifact", "PRD-DEEP@1",
            "--run-id", "deep",
        )
        workspace = self.root / "acceptance/2026/q4/team/sample-project"
        complete_sections(workspace / "features/checkout/requirement-spec.md")
        self.invoke("gate", *self.project, "--run-id", "deep")
        manifest = workspace / "runs/deep/artifacts/REQ-DEEP.json"
        self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["validation"]["status"], "passed")
        self.invoke("gate", *self.project, "--run-id", "deep", "--artifact-id", "REQ-DEEP", "--mark-ready")
        self.assertIn("READY", self.invoke("status", "--run-id", "deep"))
        self.invoke("explain", "--run-id", "deep")

        root_profile = profile.rename(self.root / "project-outside-config.yaml")
        self.invoke("status", "--run-id", "deep")
        external_profile = self.root / "profiles" / "sample-project.yaml"
        external_profile.parent.mkdir()
        root_profile.rename(external_profile)
        explicit = ("--project", str(external_profile))
        self.invoke("record", *explicit, "--run-id", "deep", "--note", "explicit profile")
        self.invoke("status", *explicit, "--run-id", "deep")
        self.invoke("explain", *explicit, "--run-id", "deep")

    def test_reuse_and_republish_pin_the_material_revision(self) -> None:
        self.intake("original")
        self.invoke(
            "scaffold", *self.project, *self.workflow, "--capability", "requirement-specification",
            "--scope", "checkout", "--artifact-id", "REQ-001", "--source-artifact", self.source,
            "--run-id", "original",
        )
        complete_sections(self.document)
        publish = ("gate", *self.project, "--run-id", "original", "--artifact-id", "REQ-001", "--mark-ready")
        self.invoke(*publish)
        self.invoke(*publish)

        self.intake("reuse")
        self.assertIn("reuse REQ-001@1", self.plan("reuse"))
        self.invoke("run", *self.project, *self.workflow, "--capability", "requirement-specification", "--run-id", "reuse")
        self.invoke("gate", *self.project, "--run-id", "reuse")
        state = json.loads(run_state_path(self.root, "reuse").read_text(encoding="utf-8"))
        self.assertEqual(state["artifacts"][0]["inventory_revision"], 1)

        downstream = self.document.with_name("derived.md")
        downstream.write_text("Old revision evidence.\n", encoding="utf-8")
        self.invoke(
            "register", *self.project, "--scope", "checkout", "--artifact-id", "DERIVED",
            "--type", "derived_summary", "--content", str(downstream), "--source-artifact", "REQ-001@1", "--ready",
        )
        self.document.write_text(self.document.read_text(encoding="utf-8") + "\nRevised content.\n", encoding="utf-8")
        self.invoke(*publish)
        inventory = {record.artifact_id: record for record in load_inventory(self.root, ARTIFACT_PROFILE).records}
        self.assertEqual(inventory["REQ-001"].revision, 2)
        self.assertEqual(inventory["DERIVED"].effective_status, "stale")
        blocked = self.invoke("gate", *self.project, "--run-id", "reuse", status=1)
        self.assertIn("reused artifact REQ-001@1 is no longer ready", blocked)
        self.assertIn("reuse REQ-001@2", self.plan("reuse"))
        self.invoke("run", *self.project, *self.workflow, "--capability", "requirement-specification", "--run-id", "reuse")
        self.invoke("gate", *self.project, "--run-id", "reuse")

    def test_cross_scope_plan_and_scaffold_leave_the_run_unchanged(self) -> None:
        self.intake("scoped")
        self.plan("scoped")
        before = run_state_path(self.root, "scoped").read_bytes()
        other = write_ready(self.root, "PRD-OTHER", "prd", "other")
        self.assertIn("belongs to scope checkout, not other", self.plan("scoped", "other", status=1))
        blocked = self.invoke(
            "scaffold", *self.project, *self.workflow, "--capability", "requirement-specification",
            "--scope", "other", "--artifact-id", "REQ-OTHER", "--source-artifact", other,
            "--run-id", "scoped", status=1,
        )
        self.assertIn("belongs to scope checkout, not other", blocked)
        blocked = self.invoke(
            "register", *self.project, "--scope", "other", "--artifact-id", "REQ-OTHER",
            "--type", "requirement_spec", "--content", str(self.root / "outputs/sample-project/other/prd/PRD-OTHER.md"),
            "--run-id", "scoped", status=1,
        )
        self.assertIn("belongs to scope checkout, not other", blocked)
        self.assertEqual(run_state_path(self.root, "scoped").read_bytes(), before)
        self.assertFalse((self.root / "outputs/sample-project/features/other/requirement-spec.md").exists())


class RunlessCommandTests(PlanRecordBoundaryTests):
    """status, explain, and record must not invent a run either."""

    def _run(self, command: str, *argv: str) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            status = main([command, "--root", str(self.root), *argv])
        return status, output.getvalue()

    def test_status_on_a_missing_run_fails(self) -> None:
        status, text = self._run("status", "--run-id", "missing-run")
        self.assertEqual(status, 1, text)
        self.assertIn("ERROR run missing-run does not exist", text)

    def test_explain_on_a_missing_run_fails(self) -> None:
        status, text = self._run("explain", "--run-id", "missing-run")
        self.assertEqual(status, 1, text)
        self.assertIn("ERROR run missing-run does not exist", text)

    def test_record_on_a_missing_run_fails(self) -> None:
        status, text = self._run(
            "record",
            "--run-id",
            "missing-run",
            "--repository-evidence",
            "dev=README.md@commit=abc1234",
            "--knowledge-used",
            "knowledge/x.md",
        )
        self.assertEqual(status, 1, text)
        self.assertIn("ERROR run missing-run does not exist", text)

    def test_status_reports_goal_and_plan(self) -> None:
        from tools.lifecycle import record_plan

        record_plan(
            root=self.root,
            run_id="bug-run",
            goal="regression_report",
            steps=[
                {
                    "capability_id": "bug-intake",
                    "phase": "Bug Intake",
                    "produces": [],
                }
            ],
        )
        _, text = self._run("status", "--run-id", "bug-run")
        self.assertIn("GOAL regression_report", text)
        self.assertIn("steps=1", text)
        self.assertIn("CAPABILITY", text)


