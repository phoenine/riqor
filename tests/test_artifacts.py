from __future__ import annotations

import re
import json
import shutil
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import yaml

from tools.artifacts import ArtifactActionError, gate_artifact, scaffold_artifact
from tools.contracts import load_yaml
from tools.jsonio import file_lock as real_file_lock
from tools.lifecycle import prepare_run, record_run_evidence
from tools.planner import load_capabilities
from tools.stage_gate import check_state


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


def prepare_root(root: Path) -> None:
    shutil.copytree(ROOT / "templates", root / "templates")
    shutil.copytree(ROOT / "workflows", root / "workflows")
    shutil.copytree(ROOT / "skills", root / "skills")


def write_ready(
    root: Path,
    artifact_id: str,
    artifact_type: str,
    scope: str,
    revision: int = 1,
    *,
    profile: dict | None = None,
) -> str:
    artifacts = ((profile or PROFILE).get("artifacts") or {}).get("root") or "outputs"
    if not Path(artifacts).parts or Path(artifacts).parts[-1] != "sample-project":
        artifacts = f"{artifacts}/sample-project"
    directory = root / artifacts / scope / artifact_type
    directory.mkdir(parents=True, exist_ok=True)
    content_path = directory / f"{artifact_id}.md"
    content_path.write_text(f"# {artifact_id}\n\nReady input.\n", encoding="utf-8")
    relative_content = content_path.relative_to(root).as_posix()
    metadata = {
        "schema_version": 1,
        "id": artifact_id,
        "type": artifact_type,
        "project_id": "sample-project",
        "scope_id": scope,
        "tracks": ["backend"],
        "status": "ready",
        "revision": revision,
        "content_path": relative_content,
        "source_artifacts": [],
        "evidence": [],
        "validation": {"status": "passed"},
    }
    manifest = (
        root
        / artifacts
        / "runs"
        / f"source-{artifact_id}"
        / "artifacts"
        / f"{artifact_id}.json"
    )
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    return f"{artifact_id}@{revision}"


def complete_sections(path: Path) -> None:
    content = path.read_text(encoding="utf-8")
    content = re.sub(r"<[^>\n]+>", "completed", content)
    content = content.replace("TBD", "completed").replace("XXX", "001")
    if "# 需求说明书" in content:
        content = content.replace(
            "**依据**：completed · completed · completed",
            "**依据**：明确来源 · 已确认 · PRD §1",
        )
    if "# 风险分析" in content:
        content = content.replace(
            "**Risk Type**：completed", "**Risk Type**：functional"
        ).replace("**状态**：completed", "**状态**：pending_validation").replace(
            "**等级**：completed", "**等级**：P2"
        )
    if "# 测试点" in content:
        for risk_type in (
            "security",
            "availability_resilience",
            "performance",
            "compatibility",
        ):
            content = content.replace(
                f"| {risk_type} | completed | completed |",
                f"| {risk_type} | not_applicable | non-platform test scope |",
            )
    path.write_text(content + "\nCompleted artifact content.\n", encoding="utf-8")


class ArtifactLifecycleTests(unittest.TestCase):
    def test_scaffold_rolls_back_when_run_registration_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            (root / "outputs/sample-project/runs/demo").mkdir(parents=True, exist_ok=True)
            (root / "outputs/sample-project/runs/demo/state.json").write_text(
                '{"schema_version": 5, "run_id": "demo"}\n', encoding="utf-8"
            )
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            with patch("tools.artifacts.register_artifact", return_value=False):
                with self.assertRaisesRegex(ArtifactActionError, "run state does not exist"):
                    scaffold_artifact(
                        root=root,
                        profile=PROFILE,
                        capability=capability,
                        scope_id="checkout",
                        artifact_id="REQ-001",
                        source_references=[source],
                        tracks=["backend"],
                        run_id="demo",
                    )
            output = root / "outputs/sample-project/checkout/requirement_spec"
            self.assertFalse((output / "REQ-001.md").exists())
            self.assertFalse((output / "REQ-001.artifact.yaml").exists())

    def test_scaffold_state_entry_omits_evidence_but_manifest_keeps_it(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            state_path = root / "outputs/sample-project/runs/demo/state.json"
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                '{"schema_version": 5, "run_id": "demo"}\n', encoding="utf-8"
            )
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            scaffold = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
                run_id="demo",
            )
            state = json.loads(state_path.read_text(encoding="utf-8"))
            entry = state["artifacts"][0]
            self.assertEqual(entry["id"], "REQ-001")
            self.assertNotIn("evidence", entry)
            manifest = json.loads(
                (root / scaffold.manifest_path).read_text(encoding="utf-8")
            )
            self.assertIn("evidence", manifest)

    def test_gate_rejects_a_different_run_than_the_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            (root / "outputs/sample-project/runs/demo").mkdir(parents=True, exist_ok=True)
            (root / "outputs/sample-project/runs/demo/state.json").write_text(
                '{"schema_version": 5, "run_id": "demo"}\n', encoding="utf-8"
            )
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            scaffold = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
                run_id="demo",
            )
            complete_sections(root / scaffold.content_path)
            result = gate_artifact(
                root=root, profile=PROFILE, artifact_id="REQ-001", run_id="other-run"
            )
            self.assertFalse(result.passed)
            self.assertIn("artifact belongs to run demo, not other-run", result.errors)

    def test_gate_always_records_the_phase_result(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            state_path = root / "outputs/sample-project/runs/demo/state.json"
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text('{"run_id": "demo", "schema_version": 5}\n', encoding="utf-8")
            result = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
                run_id="demo",
            )
            complete_sections(root / result.content_path)
            state_path.write_text(
                '{"schema_version": 5, "run_id": "demo", '
                f'"artifacts": [{{"id": "REQ-001", "path": "{result.content_path}"}}]}}\n',
                encoding="utf-8",
            )
            with (
                patch("tools.artifacts.check_state", return_value=[]),
                patch("tools.artifacts.write_gate_result") as write_result,
            ):
                checked = gate_artifact(
                    root=root, profile=PROFILE, artifact_id="REQ-001", run_id="demo"
                )
                self.assertTrue(checked.passed)
                self.assertFalse(checked.marked_ready)
                write_result.assert_called_once()
                self.assertTrue(write_result.call_args.kwargs["promote_artifacts"])
                ready = gate_artifact(
                    root=root,
                    profile=PROFILE,
                    artifact_id="REQ-001",
                    mark_ready=True,
                    run_id="demo",
                )
                self.assertTrue(ready.passed)
                self.assertTrue(ready.marked_ready)
                self.assertEqual(write_result.call_count, 2)

    def test_gate_holds_the_run_lock_while_it_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            state_path = root / "outputs/sample-project/runs/demo/state.json"
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text('{"run_id": "demo", "schema_version": 5}\n', encoding="utf-8")
            scaffold = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
                run_id="demo",
            )
            complete_sections(root / scaffold.content_path)
            state_path.write_text(
                '{"schema_version": 5, "run_id": "demo", '
                f'"artifacts": [{{"id": "REQ-001", "path": "{scaffold.content_path}"}}]}}\n',
                encoding="utf-8",
            )
            locked: list[Path] = []

            def recording_lock(path, **kwargs):
                locked.append(Path(path))
                return real_file_lock(path, **kwargs)

            with (
                patch("tools.artifacts.check_state", return_value=[]),
                patch("tools.artifacts.write_gate_result"),
                patch("tools.artifacts.file_lock", recording_lock),
            ):
                result = gate_artifact(
                    root=root, profile=PROFILE, artifact_id="REQ-001", run_id="demo"
                )
            self.assertTrue(result.passed)
            self.assertEqual([path.resolve() for path in locked], [state_path.resolve()])

    def test_scaffold_gate_and_mark_ready(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            result = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
            )
            self.assertEqual(
                result.content_path,
                Path("outputs/sample-project/features/checkout/requirement-spec.md"),
            )
            self.assertEqual(
                result.manifest_path,
                Path("outputs/sample-project/runs/inventory-only/artifacts/REQ-001.json"),
            )
            manifest = load_yaml(root / result.manifest_path)
            self.assertEqual(manifest["status"], "draft")
            content_path = root / result.content_path
            self.assertFalse(content_path.read_text(encoding="utf-8").startswith("---"))
            original = content_path.read_text(encoding="utf-8")
            content_path.write_text(original.replace("# 需求说明书", "# Draft"), encoding="utf-8")
            blocked = gate_artifact(root=root, profile=PROFILE, artifact_id="REQ-001")
            self.assertFalse(blocked.passed)
            self.assertTrue(any("missing template section" in error for error in blocked.errors))
            content_path.write_text(original, encoding="utf-8")
            complete_sections(content_path)
            passed = gate_artifact(
                root=root, profile=PROFILE, artifact_id="REQ-001", mark_ready=True
            )
            self.assertTrue(passed.passed)
            self.assertTrue(passed.marked_ready)
            ready = load_yaml(root / result.manifest_path)
            self.assertEqual(ready["status"], "ready")
            self.assertEqual(ready["validation"]["status"], "passed")
            self.assertRegex(ready["content_sha256"], r"^[a-f0-9]{64}$")

    def test_untouched_scaffold_cannot_be_marked_ready(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
            )

            result = gate_artifact(
                root=root, profile=PROFILE, artifact_id="REQ-001", mark_ready=True
            )

            self.assertFalse(result.passed)
            self.assertTrue(any("untouched managed template" in error for error in result.errors))

    def test_scaffold_requires_declared_input_types(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            with self.assertRaisesRegex(ArtifactActionError, "missing required source types"):
                scaffold_artifact(
                    root=root,
                    profile=PROFILE,
                    capability=capability,
                    scope_id="checkout",
                    artifact_id="REQ-001",
                    source_references=[],
                    tracks=["backend"],
                )

    def test_feature_scaffold_rejects_cross_scope_input(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-OTHER", "prd", "other")
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            with self.assertRaisesRegex(ArtifactActionError, "cross-scope"):
                scaffold_artifact(
                    root=root,
                    profile=PROFILE,
                    capability=capability,
                    scope_id="checkout",
                    artifact_id="REQ-001",
                    source_references=[source],
                    tracks=["backend"],
                )

    def test_release_capability_allows_explicit_cross_scope_input(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "SCOPE-001", "release_scope", "release-sources")
            capability = next(
                item
                for item in load_capabilities(root, "release-acceptance").records
                if item.capability_id == "release-acceptance-plan"
            )
            result = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="release-1.0",
                artifact_id="PLAN-001",
                source_references=[source],
                tracks=["backend"],
            )
            self.assertTrue((root / result.manifest_path).is_file())

    def test_gate_blocks_when_source_revision_changes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            result = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
            )
            complete_sections(root / result.content_path)
            prd_manifest = root / "outputs/sample-project/runs/source-PRD-001/artifacts/PRD-001.json"
            prd = json.loads(prd_manifest.read_text(encoding="utf-8"))
            prd["revision"] = 2
            prd_manifest.write_text(json.dumps(prd), encoding="utf-8")

            gated = gate_artifact(root=root, profile=PROFILE, artifact_id="REQ-001")
            self.assertFalse(gated.passed)
            self.assertIn(
                "source artifact is missing or revision changed: PRD-001@1 "
                "(current PRD-001@2)",
                gated.errors,
            )

    def test_gate_blocks_when_content_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            result = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
            )
            (root / result.content_path).unlink()

            gated = gate_artifact(root=root, profile=PROFILE, artifact_id="REQ-001")

            self.assertFalse(gated.passed)
            self.assertIn(
                f"artifact content does not exist: {result.content_path}", gated.errors
            )


class ArtifactRevisionTests(unittest.TestCase):
    def _prepare(self, root: Path) -> tuple[str, object, object, Path]:
        prepare_root(root)
        source = write_ready(root, "PRD-001", "prd", "checkout")
        capability = next(
            item
            for item in load_capabilities(root, "feature-quality").records
            if item.capability_id == "requirement-specification"
        )
        prepared = prepare_run(
            root=root,
            profile=PROFILE,
            capability=capability,
            run_id="demo",
            tracks=["backend"],
        )
        scaffold = scaffold_artifact(
            root=root,
            profile=PROFILE,
            capability=capability,
            scope_id="checkout",
            artifact_id="REQ-001",
            source_references=[source],
            tracks=["backend"],
            run_id="demo",
        )
        complete_sections(root / scaffold.content_path)
        state_path = prepared.state_path
        if not state_path.is_absolute():
            state_path = root / state_path
        return source, capability, scaffold, state_path

    def test_mark_ready_refuses_an_artifact_from_an_earlier_phase(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, _, scaffold, state_path = self._prepare(root)
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["phase"] = "Intake"
            state_path.write_text(json.dumps(state), encoding="utf-8")

            with patch("tools.artifacts.check_state", return_value=[]):
                result = gate_artifact(
                    root=root,
                    profile=PROFILE,
                    artifact_id="REQ-001",
                    mark_ready=True,
                    run_id="demo",
                )

            self.assertFalse(result.passed)
            self.assertIn(
                "produced in phase Requirement Specification, not the current phase Intake",
                result.errors[0],
            )
            manifest = json.loads((root / scaffold.manifest_path).read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "draft")

    def test_record_repairs_the_projection_from_the_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, _, scaffold, state_path = self._prepare(root)
            with patch("tools.artifacts.check_state", return_value=[]):
                gated = gate_artifact(
                    root=root,
                    profile=PROFILE,
                    artifact_id="REQ-001",
                    mark_ready=True,
                    run_id="demo",
                )
            self.assertTrue(gated.passed)
            # Simulate a run written by a tool that never copied the verdict back.
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["artifacts"][0]["validation"] = {"status": "pending"}
            state_path.write_text(json.dumps(state), encoding="utf-8")

            record_run_evidence(
                root=root,
                run_id="demo",
                knowledge_used=[],
                knowledge_plan_status="not_needed",
                knowledge_plan_summary=None,
                knowledge_plan_evidence=[],
                notes=["kept"],
                profile=PROFILE,
            )

            repaired = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(repaired["artifacts"][0]["validation"]["status"], "passed")
            self.assertEqual((root / scaffold.manifest_path).exists(), True)

    def test_scaffold_asks_for_revise_instead_of_refusing_a_known_id(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, capability, _, _ = self._prepare(root)
            with self.assertRaisesRegex(ArtifactActionError, "pass --revise"):
                scaffold_artifact(
                    root=root,
                    profile=PROFILE,
                    capability=capability,
                    scope_id="checkout",
                    artifact_id="REQ-001",
                    source_references=[source],
                    tracks=["backend"],
                    run_id="demo",
                )

    def test_revise_reopens_a_published_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, capability, scaffold, state_path = self._prepare(root)
            with patch("tools.artifacts.check_state", return_value=[]):
                self.assertTrue(
                    gate_artifact(
                        root=root,
                        profile=PROFILE,
                        artifact_id="REQ-001",
                        mark_ready=True,
                        run_id="demo",
                    ).passed
                )
            content_before = (root / scaffold.content_path).read_text(encoding="utf-8")

            revised = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
                run_id="demo",
                revise=True,
            )

            manifest = json.loads((root / revised.manifest_path).read_text(encoding="utf-8"))
            self.assertEqual(manifest["revision"], 2)
            self.assertEqual(manifest["status"], "draft")
            self.assertEqual(manifest["validation"]["status"], "pending")
            self.assertNotIn("content_sha256", manifest)
            self.assertEqual((root / revised.content_path).read_text(encoding="utf-8"), content_before)
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["artifacts"][0]["validation"]["status"], "pending")

    def test_revise_records_the_new_source_revision(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, capability, _, state_path = self._prepare(root)
            with patch("tools.artifacts.check_state", return_value=[]):
                gated = gate_artifact(
                    root=root,
                    profile=PROFILE,
                    artifact_id="REQ-001",
                    mark_ready=True,
                    run_id="demo",
                )
            self.assertTrue(gated.passed)
            upgraded = write_ready(root, "PRD-001", "prd", "checkout", revision=2)

            revised = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[upgraded],
                tracks=["backend"],
                run_id="demo",
                revise=True,
            )

            manifest = json.loads((root / revised.manifest_path).read_text(encoding="utf-8"))
            self.assertEqual(manifest["source_artifacts"], [upgraded])
            state = json.loads(state_path.read_text(encoding="utf-8"))
            entry = next(item for item in state["artifacts"] if item["id"] == "REQ-001")
            self.assertEqual(entry["source_artifacts"], [upgraded])

    def test_phase_gate_fails_when_a_source_moved_on(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, _, _, state_path = self._prepare(root)
            self.assertEqual(source, "PRD-001@1")
            with patch("tools.artifacts.check_state", return_value=[]):
                gate_artifact(
                    root=root,
                    profile=PROFILE,
                    artifact_id="REQ-001",
                    mark_ready=True,
                    run_id="demo",
                )
            write_ready(root, "PRD-001", "prd", "checkout", revision=2)
            state = json.loads(state_path.read_text(encoding="utf-8"))

            errors = check_state(state, repo_root=root, profile=PROFILE)

            self.assertIn(
                "artifact REQ-001: source artifact is missing or revision changed: "
                "PRD-001@1 (current PRD-001@2)",
                errors,
            )

    def test_both_gates_reject_draft_and_missing_sources(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, _, _, state_path = self._prepare(root)
            source_manifest = root / PROFILE["artifacts"]["root"] / "runs/source-PRD-001/artifacts/PRD-001.json"
            metadata = json.loads(source_manifest.read_text(encoding="utf-8"))
            metadata["status"] = "draft"
            source_manifest.write_text(json.dumps(metadata), encoding="utf-8")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            for problem in ("source artifact is not ready", "source artifact is missing or revision changed"):
                with self.subTest(problem=problem):
                    expected = f"{problem}: {source}"
                    phase_errors = check_state(state, repo_root=root, profile=PROFILE)
                    artifact_gate = gate_artifact(
                        root=root, profile=PROFILE, artifact_id="REQ-001", run_id="demo",
                    )
                    self.assertTrue(
                        any(item.startswith(f"artifact REQ-001: {expected}") for item in phase_errors),
                        phase_errors,
                    )
                    self.assertTrue(
                        any(item.startswith(expected) for item in artifact_gate.errors),
                        artifact_gate.errors,
                    )
                source_manifest.unlink(missing_ok=True)

    def test_refused_publish_keeps_the_phase_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, _, scaffold, state_path = self._prepare(root)
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["phase"] = "Intake"
            state["gate_results"] = [{"phase": "Intake", "status": "passed"}]
            state_path.write_text(json.dumps(state), encoding="utf-8")

            with patch("tools.artifacts.check_state", return_value=[]):
                result = gate_artifact(
                    root=root,
                    profile=PROFILE,
                    artifact_id="REQ-001",
                    mark_ready=True,
                    run_id="demo",
                )

            self.assertFalse(result.passed)
            after = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(after["gate_results"], [{"phase": "Intake", "status": "passed"}])
            self.assertEqual(after["artifacts"][0]["validation"]["status"], "pending")

    def test_scaffold_refuses_sources_that_leave_the_recorded_plan(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            first = write_ready(root, "PRD-001", "prd", "checkout")
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            prepared = prepare_run(
                root=root,
                profile=PROFILE,
                capability=capability,
                run_id="demo",
                tracks=["backend"],
            )
            state_path = prepared.state_path
            if not state_path.is_absolute():
                state_path = root / state_path
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["plan"] = [
                {
                    "capability_id": "requirement-specification",
                    "phase": "Requirement Specification",
                    "produces": ["requirement_spec"],
                    "inputs": [first],
                }
            ]
            state_path.write_text(json.dumps(state), encoding="utf-8")
            other = write_ready(root, "PRD-002", "prd", "checkout")

            with self.assertRaisesRegex(ArtifactActionError, "planned inputs are not in the source references"):
                scaffold_artifact(
                    root=root,
                    profile=PROFILE,
                    capability=capability,
                    scope_id="checkout",
                    artifact_id="REQ-001",
                    source_references=[other],
                    tracks=["backend"],
                    run_id="demo",
                )

            scaffold = scaffold_artifact(
                root=root,
                profile=PROFILE,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[first],
                tracks=["backend"],
                run_id="demo",
            )
            self.assertTrue((root / scaffold.content_path).is_file())

    def test_custom_artifacts_root_works_end_to_end(self) -> None:
        profile = {**PROFILE, "artifacts": {"root": "deliveries"}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout", profile=profile)
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            prepare_run(
                root=root,
                profile=profile,
                capability=capability,
                run_id="demo",
                tracks=["backend"],
            )
            scaffold = scaffold_artifact(
                root=root,
                profile=profile,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
                run_id="demo",
            )

            self.assertEqual(
                scaffold.content_path.as_posix(),
                "deliveries/sample-project/features/checkout/requirement-spec.md",
            )
            self.assertEqual(
                scaffold.manifest_path.as_posix(),
                "deliveries/sample-project/runs/demo/artifacts/REQ-001.json",
            )
            state = (root / "deliveries/sample-project/runs/demo/state.json")
            self.assertTrue(state.is_file())

    def test_artifacts_root_without_the_project_id_lands_in_the_workspace(self) -> None:
        profile = {**PROFILE, "artifacts": {"root": "outputs"}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prepare_root(root)
            source = write_ready(root, "PRD-001", "prd", "checkout")
            state_path = root / "outputs/sample-project/runs/demo/state.json"
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                '{"schema_version": 5, "run_id": "demo"}\n', encoding="utf-8"
            )
            capability = next(
                item
                for item in load_capabilities(root, "feature-quality").records
                if item.capability_id == "requirement-specification"
            )
            scaffold = scaffold_artifact(
                root=root,
                profile=profile,
                capability=capability,
                scope_id="checkout",
                artifact_id="REQ-001",
                source_references=[source],
                tracks=["backend"],
                run_id="demo",
            )
            self.assertEqual(
                scaffold.content_path.as_posix(),
                "outputs/sample-project/features/checkout/requirement-spec.md",
            )
            self.assertEqual(
                scaffold.manifest_path.as_posix(),
                "outputs/sample-project/runs/demo/artifacts/REQ-001.json",
            )


if __name__ == "__main__":
    unittest.main()
