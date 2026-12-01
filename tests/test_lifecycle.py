from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.lifecycle import (
    LifecycleError,
    explain_run,
    gate_run,
    prepare_run,
    record_plan,
    record_run_evidence,
    required_skills_for,
    run_status,
)
from helpers import run_state_path
from tools.planner import load_capabilities
from tools.run_state import default_state


ROOT = Path(__file__).resolve().parents[1]
PROFILE = {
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


class LifecycleTests(unittest.TestCase):
    def test_intake_gate_can_precede_artifact_phase_in_the_same_run(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copytree(ROOT / "skills", root / "skills")
            shutil.copytree(ROOT / "workflows", root / "workflows")
            capabilities = load_capabilities(ROOT, "feature-quality").records
            intake = next(item for item in capabilities if item.capability_id == "feature-intake")
            requirement = next(
                item for item in capabilities if item.capability_id == "requirement-specification"
            )

            prepare_run(
                root=root,
                profile=PROFILE,
                capability=intake,
                run_id="checkout",
                tracks=["backend"],
            )
            record_run_evidence(
                root=root,
                run_id="checkout",
                knowledge_used=[
                    "path=skills/requirement-analysis/references/intake-sources.md,purpose=intake"
                ],
                knowledge_plan_status="not_needed",
                knowledge_plan_summary="Current knowledge is sufficient.",
                knowledge_plan_evidence=[],
                notes=["intake_input:PRD-001"],
            )
            recorded = json.loads(run_state_path(root, "checkout").read_text(encoding="utf-8"))
            self.assertEqual(recorded["events"][-1]["type"], "evidence_recorded")
            self.assertIn("knowledge_used +1", recorded["events"][-1]["details"])
            self.assertIn("notes +1", recorded["events"][-1]["details"])
            self.assertEqual(gate_run(root, "checkout"), [])

            prepare_run(
                root=root,
                profile=PROFILE,
                capability=requirement,
                run_id="checkout",
                tracks=["backend"],
            )
            _state, blockers = run_status(root, "checkout")
            self.assertFalse(any("predecessor gate" in item for item in blockers), blockers)

    def test_prepare_run_reuses_run_state_and_phase_skill_contracts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copytree(ROOT / "skills", root / "skills")
            shutil.copytree(ROOT / "workflows", root / "workflows")
            capability = next(
                item
                for item in load_capabilities(ROOT, "feature-quality").records
                if item.capability_id == "test-point-design"
            )
            result = prepare_run(
                root=root,
                profile=PROFILE,
                capability=capability,
                run_id="checkout-test-design",
                tracks=["backend"],
            )
            self.assertEqual(result.state["entry"], "feature-quality")
            self.assertEqual(result.state["phase"], "Test Design")
            self.assertEqual(
                result.state["required_skills"],
                ["agent-next", "test-analysis", "test-case-design"],
            )
            self.assertEqual(
                {item["supports_phase"] for item in result.state["skill_receipts"]},
                {"Test Design"},
            )

    def test_explain_reports_phase_doc_and_real_gate_blockers(self) -> None:
        capability = next(
            item
            for item in load_capabilities(ROOT, "feature-quality").records
            if item.capability_id == "requirement-specification"
        )
        run_id = "_test-lifecycle-explain"
        workspace = ROOT / "outputs" / PROFILE["project"]["id"]
        try:
            prepare_run(
                root=ROOT,
                profile=PROFILE,
                capability=capability,
                run_id=run_id,
                tracks=["backend"],
            )
            explanation = explain_run(ROOT, run_id)
            self.assertEqual(
                explanation["phase_doc"],
                "workflows/feature-quality/phases/02-requirement-specification.md",
            )
            self.assertTrue(
                any("predecessor gate passed: Intake" in item for item in explanation["blockers"])
            )
        finally:
            shutil.rmtree(workspace, ignore_errors=True)

    def test_prepare_run_records_goal_capability_and_events(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copytree(ROOT / "skills", root / "skills")
            shutil.copytree(ROOT / "workflows", root / "workflows")
            capabilities = load_capabilities(ROOT, "feature-quality").records
            requirement = next(
                item
                for item in capabilities
                if item.capability_id == "requirement-specification"
            )
            design = next(
                item
                for item in capabilities
                if item.capability_id == "test-case-design"
            )

            first = prepare_run(
                root=root,
                profile=PROFILE,
                capability=requirement,
                run_id="checkout-goal",
                tracks=["backend"],
                goal="test_cases",
            )
            self.assertEqual(first.state["goal"], "test_cases")
            self.assertEqual(
                first.state["current_capability"], "requirement-specification"
            )
            self.assertEqual(
                [event["type"] for event in first.state["events"]], ["run_prepared"]
            )
            self.assertTrue(first.state["events"][0]["at"])

            second = prepare_run(
                root=root,
                profile=PROFILE,
                capability=design,
                run_id="checkout-goal",
                tracks=["backend"],
            )
            self.assertEqual(second.state["goal"], "test_cases")
            self.assertEqual(second.state["current_capability"], "test-case-design")
            self.assertEqual(
                [event["type"] for event in second.state["events"]],
                ["run_prepared", "capability_changed"],
            )

    def test_record_plan_persists_steps_and_goal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copytree(ROOT / "skills", root / "skills")
            shutil.copytree(ROOT / "workflows", root / "workflows")
            capability = next(
                item
                for item in load_capabilities(ROOT, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            prepare_run(
                root=root,
                profile=PROFILE,
                capability=capability,
                run_id="checkout-plan",
                tracks=["backend"],
            )

            path = record_plan(
                root=root,
                run_id="checkout-plan",
                goal="test_cases",
                steps=[
                    {
                        "capability_id": "test-case-design",
                        "phase": "Test Design",
                        "produces": ["test_cases"],
                        "requires": ["test_points"],
                        "reason": "goal is missing",
                    }
                ],
                scope_id="checkout",
                project_id="sample-project",
                workflow_id="feature-quality",
            )

            state = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(state["goal"], "test_cases")
            self.assertEqual(state["plan_scope"], "checkout")
            self.assertEqual(state["plan"][0]["capability_id"], "test-case-design")
            self.assertEqual(
                [event["type"] for event in state["events"]],
                ["run_prepared", "goal_set"],
            )
            before = path.read_bytes()
            with self.assertRaises(LifecycleError) as caught:
                record_plan(
                    root=root,
                    run_id="checkout-plan",
                    goal="test_cases",
                    steps=[],
                    project_id="another-project",
                )
            self.assertIn("belongs to project sample-project", str(caught.exception))
            self.assertEqual(path.read_bytes(), before)

    def test_capability_skill_is_included_when_phase_has_no_fixed_skill(self) -> None:
        capability = next(
            item
            for item in load_capabilities(ROOT, "release-acceptance").records
            if item.capability_id == "release-execution-record"
        )
        self.assertIn("automation", required_skills_for(capability))


class KnowledgePlanStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        shutil.copytree(ROOT / "skills", self.root / "skills")
        shutil.copytree(ROOT / "workflows", self.root / "workflows")
        capability = next(
            item
            for item in load_capabilities(ROOT, "feature-quality").records
            if item.capability_id == "feature-intake"
        )
        prepare_run(
            root=self.root,
            profile=PROFILE,
            capability=capability,
            run_id="checkout",
            tracks=["backend"],
        )

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def test_record_accepts_the_normalized_spelling(self) -> None:
        record_run_evidence(
            root=self.root,
            run_id="checkout",
            knowledge_used=[],
            knowledge_plan_status="not-needed",
            knowledge_plan_summary="",
            knowledge_plan_evidence=[],
            notes=[],
        )
        state = json.loads(run_state_path(self.root, "checkout").read_text())
        self.assertEqual(state["knowledge_plan"]["status"], "not_needed")

    def test_record_rejects_an_unknown_status(self) -> None:
        with self.assertRaises(LifecycleError):
            record_run_evidence(
                root=self.root,
                run_id="checkout",
                knowledge_used=[],
                knowledge_plan_status="bogus",
                knowledge_plan_summary="",
                knowledge_plan_evidence=[],
                notes=[],
            )


class RunAccessBoundaryTests(unittest.TestCase):
    def write_state(self, root: Path, *, project_id: str = "sample-project") -> Path:
        state = default_state("demo")
        state.update(
            {
                "project_id": project_id,
                "tracks": ["backend"],
                "entry": "feature-quality",
                "workflow": "workflows/feature-quality/README.md",
                "phase": "Requirement Specification",
            }
        )
        path = root / "outputs/sample-project/runs/demo/state.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(state), encoding="utf-8")
        return path

    def test_gate_refuses_a_run_owned_by_another_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state_path = self.write_state(root)
            before = state_path.read_bytes()
            other = json.loads(json.dumps(PROFILE))
            other["project"]["id"] = "other-project"

            with self.assertRaisesRegex(
                LifecycleError, "belongs to project sample-project, not other-project"
            ):
                gate_run(root, "demo", profile=other)

            self.assertEqual(state_path.read_bytes(), before)

    def test_record_refuses_a_run_owned_by_another_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state_path = self.write_state(root)
            before = state_path.read_bytes()
            other = json.loads(json.dumps(PROFILE))
            other["project"]["id"] = "other-project"

            with self.assertRaisesRegex(
                LifecycleError, "belongs to project sample-project, not other-project"
            ):
                record_run_evidence(
                    root=root,
                    run_id="demo",
                    knowledge_used=[],
                    knowledge_plan_status=None,
                    knowledge_plan_summary=None,
                    knowledge_plan_evidence=[],
                    notes=["cross project"],
                    profile=other,
                )

            self.assertEqual(state_path.read_bytes(), before)

    def test_repeated_evidence_leaves_one_entry(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.write_state(root)
            for _ in range(2):
                record_run_evidence(
                    root=root,
                    run_id="demo",
                    knowledge_used=[],
                    knowledge_plan_status=None,
                    knowledge_plan_summary=None,
                    knowledge_plan_evidence=["knowledge/sample-project/_index.md: rule"],
                    notes=["the same note"],
                )

            state = json.loads(
                (root / "outputs/sample-project/runs/demo/state.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(state["notes"], ["the same note"])
            self.assertEqual(
                state["knowledge_plan"]["evidence"],
                ["knowledge/sample-project/_index.md: rule"],
            )


if __name__ == "__main__":
    unittest.main()
