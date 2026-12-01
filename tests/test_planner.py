from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import json
import yaml

from tools.inventory import load_inventory
from tools.planner import (
    CapabilityRecord,
    CapabilityRegistry,
    build_plan,
    load_capabilities,
)
from tools import workflow_registry


ROOT = Path(__file__).resolve().parents[1]
PROFILE = {
    "schema_version": 1,
    "project": {"id": "sample-project", "name": "Sample", "tracks": ["web"]},
    "knowledge": {
        "root": "knowledge/sample-project",
        "template": "standard-product",
        "index": "knowledge/sample-project/_index.md",
    },
    "artifacts": {"root": "outputs/sample-project"},
}


def write_ready(
    root: Path, artifact_id: str, artifact_type: str, scope: str, *, status: str = "ready"
) -> None:
    path = root / "outputs/sample-project/runs" / artifact_id / "artifacts" / f"{artifact_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = {
        "schema_version": 1,
        "id": artifact_id,
        "type": artifact_type,
        "project_id": "sample-project",
        "scope_id": scope,
        "tracks": ["web"],
        "status": status,
        "revision": 1,
        "content_path": f"outputs/sample-project/content/{artifact_id}.md",
        "source_artifacts": [],
        "evidence": [],
        "validation": {"status": "passed" if status == "ready" else "pending"},
    }
    content = root / metadata["content_path"]
    content.parent.mkdir(parents=True, exist_ok=True)
    content.write_text(f"# {artifact_id}\n", encoding="utf-8")
    path.write_text(json.dumps(metadata), encoding="utf-8")


class PlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = load_capabilities(ROOT, workflow="feature-quality")
        self.assertEqual(self.registry.errors, [])

    def test_plans_full_chain_from_prd(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-001", "prd", "checkout")
            inventory = load_inventory(root, PROFILE)
            report = build_plan(
                goal="test_cases",
                scope_id="checkout",
                inventory=inventory,
                registry=self.registry,
            )
            self.assertEqual(report.blockers, [])
            self.assertEqual(
                [step.capability_id for step in report.steps],
                [
                    "feature-intake",
                    "requirement-specification",
                    "document-risk-analysis",
                    "test-point-design",
                    "test-case-design",
                ],
            )
            requirement = next(
                step
                for step in report.steps
                if step.capability_id == "requirement-specification"
            )
            self.assertEqual(requirement.inputs, ("PRD-001@1",))

    def test_two_ready_inputs_block_instead_of_picking_one(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-001", "prd", "checkout")
            write_ready(root, "PRD-002", "prd", "checkout")
            report = build_plan(
                goal="test_cases",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=self.registry,
            )
            self.assertFalse(report.ready)
            self.assertTrue(
                any(
                    "multiple ready prd artifacts for scope checkout: "
                    "PRD-001@1, PRD-002@1" in item
                    for item in report.blockers
                ),
                report.blockers,
            )

    def test_chosen_input_resolves_the_ambiguity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-001", "prd", "checkout")
            write_ready(root, "PRD-002", "prd", "checkout")
            report = build_plan(
                goal="test_cases",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=self.registry,
                chosen_inputs=["PRD-002@1"],
            )
            self.assertTrue(report.ready, report.blockers)
            first = report.steps[1]
            self.assertIn("PRD-002@1", first.inputs)
            self.assertNotIn("PRD-001@1", first.inputs)

    def test_a_chosen_input_that_is_not_ready_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-001", "prd", "checkout")
            write_ready(root, "PRD-002", "prd", "checkout", status="draft")
            report = build_plan(
                goal="test_cases",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=self.registry,
                chosen_inputs=["PRD-002@1"],
            )
            self.assertFalse(report.ready)
            self.assertTrue(
                any("chosen input is not a ready artifact" in item for item in report.blockers),
                report.blockers,
            )

    def test_capability_loading_reads_workflow_registry_once(self) -> None:
        with patch(
            "tools.workflow_registry.load_workflows",
            wraps=workflow_registry.load_workflows,
        ) as load_workflows:
            registry = load_capabilities(ROOT, workflow="feature-quality")

        self.assertEqual(registry.errors, [])
        self.assertEqual(load_workflows.call_count, 1)

    def test_existing_requirement_is_reused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-001", "prd", "checkout")
            write_ready(root, "REQ-001", "requirement_spec", "checkout")
            report = build_plan(
                goal="test_cases",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=self.registry,
            )
            requirement_steps = [
                step
                for step in report.steps
                if step.capability_id == "requirement-specification"
            ]
            self.assertEqual(len(requirement_steps), 1)
            self.assertIn(
                "gate phase Requirement Specification before the goal",
                requirement_steps[0].reason,
            )
            self.assertEqual(requirement_steps[0].reuse_artifacts, ("REQ-001@1",))

    def test_missing_external_input_blocks_plan(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            report = build_plan(
                goal="test_cases",
                scope_id="checkout",
                inventory=load_inventory(Path(temporary), PROFILE),
                registry=self.registry,
            )
            self.assertTrue(any("missing external input prd" in item for item in report.blockers))

    def test_scope_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-OTHER", "prd", "other-feature")
            report = build_plan(
                goal="test_cases",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=self.registry,
            )
            self.assertTrue(any("missing external input prd" in item for item in report.blockers))

    def test_regression_report_is_reachable_without_execution_record(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "BUG-001", "bug_report", "bug-1605")
            write_ready(root, "REQ-001", "requirement_spec", "bug-1605")
            write_ready(root, "RISK-001", "risk_analysis", "bug-1605")
            write_ready(root, "TC-001", "test_cases", "bug-1605")
            report = build_plan(
                goal="regression_report",
                scope_id="bug-1605",
                inventory=load_inventory(root, PROFILE),
                registry=load_capabilities(ROOT, "bug-regression"),
            )
        self.assertEqual(report.blockers, [])
        self.assertTrue(report.ready)
        last = report.steps[-1]
        self.assertEqual(last.capability_id, "bug-regression-report")
        execution = next(
            step for step in report.steps if step.capability_id == "bug-execution-record"
        )
        self.assertIn("optional_skip:Execution:", execution.reason)

    def test_ready_goal_needs_no_steps(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "TC-001", "test_cases", "checkout")
            report = build_plan(
                goal="test_cases",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=self.registry,
            )
            self.assertTrue(report.ready)
            self.assertEqual(report.steps, [])

    def test_automation_implementation_uses_prepare_capability(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "TC-001", "test_cases", "checkout")
            write_ready(root, "AUTO-CLASS-001", "automation_classification", "checkout")
            report = build_plan(
                goal="automation_implementation",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=self.registry,
            )
            self.assertEqual(report.blockers, [])
            self.assertEqual(
                [step.capability_id for step in report.steps],
                [
                    "feature-intake",
                    "requirement-specification",
                    "document-risk-analysis",
                    "test-case-design",
                    "test-point-design",
                    "automation-prepare",
                ],
            )
            self.assertEqual(report.steps[-1].skill, "automation")
            self.assertEqual(report.steps[-1].reason, "produce missing automation_implementation")

    def test_plan_covers_the_decision_gate_before_the_report(self) -> None:
        registry = load_capabilities(ROOT, workflow="bug-regression")
        self.assertEqual(registry.errors, [])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "BUG-1", "bug_report", "checkout")
            write_ready(root, "REQ-1", "requirement_spec", "checkout")
            write_ready(root, "RISK-1", "risk_analysis", "checkout")
            write_ready(root, "TC-1", "test_cases", "checkout")
            report = build_plan(
                goal="regression_report",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=registry,
            )
            self.assertEqual(report.blockers, [])
            ids = [step.capability_id for step in report.steps]
            self.assertIn("bug-decision-gate", ids)
            self.assertLess(ids.index("bug-decision-gate"), ids.index("bug-regression-plan"))
            gate = report.steps[ids.index("bug-decision-gate")]
            self.assertEqual(gate.reason, "gate phase Decision Gate before the goal")

    def test_optional_phase_step_names_its_skip_note(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-1", "prd", "checkout")
            report = build_plan(
                goal="run_summary",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=self.registry,
            )
            self.assertEqual(report.blockers, [])
            ids = [step.capability_id for step in report.steps]
            self.assertIn("feature-bug-report", ids)
            self.assertIn("feature-test-report", ids)
            bug_report = report.steps[ids.index("feature-bug-report")]
            self.assertIn("optional_skip:Optional Bug Report:", bug_report.reason)

    def test_stale_artifact_is_planned_for_regeneration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-001", "prd", "checkout")
            write_ready(root, "REQ-001", "requirement_spec", "checkout")
            write_ready(root, "RISK-001", "risk_analysis", "checkout")
            risk_path = root / "outputs/sample-project/runs/RISK-001/artifacts/RISK-001.json"
            risk = json.loads(risk_path.read_text(encoding="utf-8"))
            risk["status"] = "stale"
            risk["validation"]["status"] = "pending"
            risk_path.write_text(json.dumps(risk), encoding="utf-8")

            report = build_plan(
                goal="risk_analysis",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=self.registry,
            )
            self.assertEqual(report.blockers, [])
            self.assertEqual(
                [step.capability_id for step in report.steps],
                ["feature-intake", "requirement-specification", "document-risk-analysis"],
            )
            self.assertIn("risk_analysis (stale)", report.steps[2].reason)

    def test_multiple_producers_block_instead_of_guessing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-001", "prd", "checkout")
            write_ready(root, "REQ-001", "requirement_spec", "checkout")
            duplicate = CapabilityRecord(
                path=Path("workflows/custom/capabilities/other-risk.yaml"),
                metadata={
                    "schema_version": 1,
                    "id": "other-risk-analysis",
                    "title": "Other risk analysis",
                    "requires": {"all": ["requirement_spec"]},
                    "produces": ["risk_analysis"],
                    "side_effect": False,
                    "action_class": "local_write",
                },
            )
            registry = CapabilityRegistry(records=[*self.registry.records, duplicate])
            report = build_plan(
                goal="risk_analysis",
                scope_id="checkout",
                inventory=load_inventory(root, PROFILE),
                registry=registry,
            )
            self.assertTrue(
                any("multiple capabilities produce risk_analysis" in item for item in report.blockers)
            )

    def test_multiple_workflow_packs_require_selection(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            capability = {
                "schema_version": 1,
                "id": "produce-result",
                "title": "Produce result",
                "workflow": "bug-regression",
                "phase": "Bug Intake",
                "skill": "agent-next",
                "produces": ["result"],
                "side_effect": False,
                "action_class": "local_write",
            }
            for pack in ("feature-quality", "bug-regression"):
                pack_root = root / "workflows" / pack
                (pack_root / "phases").mkdir(parents=True)
                (pack_root / "README.md").write_text(f"# {pack}\n", encoding="utf-8")
                (pack_root / "phases/01-phase.md").write_text("# Phase\n", encoding="utf-8")
                (pack_root / "workflow.yaml").write_text(
                    yaml.safe_dump(
                        {
                            "schema_version": 1,
                            "id": pack,
                            "readme": "README.md",
                            "scope_directory": "results",
                            "phases": [
                                {
                                    "name": "Bug Intake",
                                    "document": "phases/01-phase.md",
                                    "gate": {},
                                }
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                path = root / "workflows" / pack / "capabilities" / "result.yaml"
                path.parent.mkdir(parents=True)
                path.write_text(yaml.safe_dump(capability), encoding="utf-8")
            skill_path = root / "skills" / "agent-next" / "SKILL.md"
            skill_path.parent.mkdir(parents=True)
            skill_path.write_text("---\nname: agent-next\ndescription: test fixture\n---\n", encoding="utf-8")

            unresolved = load_capabilities(root)
            self.assertTrue(
                any("multiple workflow packs found" in error for error in unresolved.errors)
            )
            selected = load_capabilities(root, workflow="bug-regression")
            self.assertEqual(selected.errors, [])
            self.assertEqual(selected.workflow, "bug-regression")

    def test_custom_workflow_uses_manifest_phase_order(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pack = root / "workflows/custom-quality"
            (pack / "capabilities").mkdir(parents=True)
            (pack / "phases").mkdir()
            (pack / "README.md").write_text("# Custom\n", encoding="utf-8")
            for filename in ("01-intake.md", "02-review.md"):
                (pack / "phases" / filename).write_text("# Phase\n", encoding="utf-8")
            (pack / "workflow.yaml").write_text(
                yaml.safe_dump(
                    {
                        "schema_version": 1,
                        "id": "custom-quality",
                        "readme": "README.md",
                        "scope_directory": "reviews",
                        "phases": [
                            {
                                "name": "Intake",
                                "document": "phases/01-intake.md",
                                "gate": {},
                            },
                            {
                                "name": "Review",
                                "document": "phases/02-review.md",
                                "gate": {},
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            capabilities = [
                {
                    "schema_version": 1,
                    "id": "custom-intake",
                    "title": "Custom intake",
                    "workflow": "custom-quality",
                    "phase": "Intake",
                    "produces": [],
                    "skill": "custom-skill",
                    "side_effect": False,
                    "action_class": "local_write",
                },
                {
                    "schema_version": 1,
                    "id": "custom-review",
                    "title": "Custom review",
                    "workflow": "custom-quality",
                    "phase": "Review",
                    "produces": ["custom_result"],
                    "skill": "custom-skill",
                    "side_effect": False,
                    "action_class": "local_write",
                },
            ]
            for capability in capabilities:
                (pack / "capabilities" / f"{capability['id']}.yaml").write_text(
                    yaml.safe_dump(capability), encoding="utf-8"
                )
            skill = root / "skills/custom-skill/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text(
                "---\nname: custom-skill\ndescription: test fixture\n---\n",
                encoding="utf-8",
            )

            registry = load_capabilities(root, workflow="custom-quality")
            self.assertEqual(registry.errors, [])
            report = build_plan(
                goal="custom_result",
                scope_id="review-1",
                inventory=load_inventory(root, PROFILE),
                registry=registry,
            )
            self.assertEqual(report.blockers, [])
            self.assertEqual(
                [step.capability_id for step in report.steps],
                ["custom-intake", "custom-review"],
            )

    def test_plan_loads_the_workflow_tables_once(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_ready(root, "PRD-001", "prd", "checkout")
            with patch(
                "tools.workflow_registry.load_workflows",
                wraps=workflow_registry.load_workflows,
            ) as load_workflows:
                report = build_plan(
                    goal="test_cases",
                    scope_id="checkout",
                    inventory=load_inventory(root, PROFILE),
                    registry=self.registry,
                )
        self.assertEqual(report.blockers, [])
        self.assertLessEqual(load_workflows.call_count, 2)


if __name__ == "__main__":
    unittest.main()
