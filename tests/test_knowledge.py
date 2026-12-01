from __future__ import annotations

import hashlib
import json
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from tools.cli import main
from tools import knowledge
from tools.contracts import load_markdown_frontmatter, validate_schema
from helpers import run_state_path
from tools.knowledge import KnowledgeError, confirm_proposals, pending_proposals
from tools.lifecycle import record_run_evidence
from tools.run_state import default_state


PROFILE = {
    "schema_version": 1,
    "project": {
        "id": "sample-project",
        "name": "Sample",
        "tracks": ["default"],
        "default_track": "default",
    },
    "knowledge": {
        "root": "knowledge/sample-project",
        "template": "standard-product",
        "index": "knowledge/sample-project/_index.md",
    },
}


def prepare_run(root: Path, *, source_status: str = "passed") -> Path:
    state = default_state("demo")
    state.update(
        {
            "project_id": "sample-project",
            "tracks": ["default"],
            "entry": "feature-quality",
            "workflow": "workflows/feature-quality/README.md",
            "phase": "Requirement Specification",
            "artifacts": [
                {
                    "id": "REQ-001",
                    "type": "requirement_spec",
                    "path": "outputs/sample/requirement-spec.md",
                    "producer_phase": "Requirement Specification",
                    "source_artifacts": [],
                    "validation": {"status": source_status},
                }
            ],
        }
    )
    state_path = root / "outputs/shop-platform/runs/demo/state.json"
    state_path.parent.mkdir(parents=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")
    knowledge_root = root / "knowledge/sample-project"
    knowledge_root.mkdir(parents=True)
    (knowledge_root / "_index.md").write_text(
        "---\nid: sample-index\ntitle: Sample Knowledge\ntype: index\n"
        "confidence: confirmed\n---\n\n# Sample Knowledge\n",
        encoding="utf-8",
    )
    proposal = root / "outputs/shop-platform/runs/demo/order-timeout.yaml"
    proposal.write_text(
        "schema_version: 1\n"
        "path: knowledge/sample-project/business-rules/order-timeout.md\n"
        "title: Order timeout\n"
        "type: business_rule\n"
        "summary: Stable order timeout rule\n"
        "content: Orders expire after the configured timeout.\n"
        "source_artifact: REQ-001\n",
        encoding="utf-8",
    )
    return proposal


def record(root: Path, proposal: Path, profile: dict | None = None) -> dict:
    state_path = record_run_evidence(
        root=root,
        run_id="demo",
        profile=profile,
        knowledge_used=[],
        knowledge_plan_status=None,
        knowledge_plan_summary=None,
        knowledge_plan_evidence=[],
        notes=[],
        knowledge_proposal_files=[proposal.relative_to(root)],
    )
    return json.loads(state_path.read_text(encoding="utf-8"))


class KnowledgeLifecycleTests(unittest.TestCase):
    def test_confirms_page_with_nested_index(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            record(root, prepare_run(root))
            profile = deepcopy(PROFILE)
            original = root / profile["knowledge"]["index"]
            nested = original.parent / "index" / "_index.md"
            nested.parent.mkdir()
            original.rename(nested)
            profile["knowledge"]["index"] = nested.relative_to(root).as_posix()

            written = confirm_proposals(
                root=root, profile=profile, run_id="demo", source_artifact="REQ-001", confirmed_by="user",
            )

            self.assertTrue((root / written[0]).is_file())
            self.assertIn("../business-rules/order-timeout.md", nested.read_text(encoding="utf-8"))

    def test_state_write_failure_rolls_back_page_and_index_before_retry(self) -> None:
        from threading import Thread

        from tools.jsonio import LockTimeoutError, file_lock

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            record(root, prepare_run(root))
            state_path = run_state_path(root, "demo")
            index_path = root / PROFILE["knowledge"]["index"]
            knowledge_root = index_path.parent
            domain_index = knowledge_root / "business-rules" / "_index.md"
            domain_index.parent.mkdir()
            domain_index.write_text("# Business rules\n", encoding="utf-8")
            backlinks = knowledge_root / "backlinks.md"
            backlinks.write_bytes(b"previous backlinks\n")
            before_state = state_path.read_bytes()
            before_index = index_path.read_bytes()
            before_domain_index = domain_index.read_bytes()
            before_backlinks = backlinks.read_bytes()
            replace = knowledge._replace_file
            lock_attempts: list[bool] = []

            def try_library_lock() -> None:
                try:
                    with file_lock(knowledge_root, lock_path=knowledge_root / ".index.lock", timeout=0.1):
                        lock_attempts.append(True)
                except LockTimeoutError:
                    lock_attempts.append(False)

            def fail_state_write(path: Path, content: bytes) -> None:
                if Path(path).resolve() == state_path.resolve():
                    worker = Thread(target=try_library_lock)
                    worker.start()
                    worker.join(timeout=5)
                    raise OSError("simulated state write failure")
                replace(path, content)

            arguments = dict(root=root, profile=PROFILE, run_id="demo", source_artifact="REQ-001", confirmed_by="user")
            with patch("tools.knowledge._replace_file", side_effect=fail_state_write):
                with self.assertRaisesRegex(KnowledgeError, "simulated state write failure"):
                    confirm_proposals(**arguments)

            self.assertEqual(index_path.read_bytes(), before_index)
            self.assertEqual(domain_index.read_bytes(), before_domain_index)
            self.assertEqual(backlinks.read_bytes(), before_backlinks)
            self.assertEqual(lock_attempts, [False])
            self.assertEqual(state_path.read_bytes(), before_state)
            self.assertFalse((root / "knowledge/sample-project/business-rules/order-timeout.md").exists())
            self.assertEqual(len(confirm_proposals(**arguments)), 1)

    def test_recording_proposal_does_not_write_knowledge(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)

            state = record(root, proposal)

            target = root / "knowledge/sample-project/business-rules/order-timeout.md"
            self.assertFalse(target.exists())
            self.assertEqual(state["knowledge_plan"]["status"], "proposed")
            self.assertEqual(len(pending_proposals(state, "REQ-001")), 1)

    def test_confirm_writes_valid_page_and_updates_index_and_state(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            record(root, proposal)

            written = confirm_proposals(
                root=root,
                profile=PROFILE,
                run_id="demo",
                source_artifact="REQ-001",
                confirmed_by="user",
            )

            self.assertEqual(
                written,
                [Path("knowledge/sample-project/business-rules/order-timeout.md")],
            )
            page = root / written[0]
            frontmatter = load_markdown_frontmatter(page)
            self.assertEqual(validate_schema(frontmatter, "knowledge-page"), [])
            self.assertEqual(frontmatter["confidence"], "confirmed")
            source = frontmatter["sources"][0]
            self.assertEqual(source["locator"], "run-state:demo#REQ-001@1")
            self.assertTrue(source["revision"].startswith("sha256:"))
            self.assertIn("Orders expire", page.read_text(encoding="utf-8"))
            index = (root / PROFILE["knowledge"]["index"]).read_text(encoding="utf-8")
            self.assertIn("[Order timeout](business-rules/order-timeout.md)", index)
            state = json.loads(run_state_path(root, "demo").read_text(encoding="utf-8"))
            self.assertEqual(validate_schema(state, "run-state"), [])
            self.assertEqual(state["knowledge_plan"]["status"], "confirmed")
            self.assertEqual(state["knowledge_proposed_updates"][0]["status"], "confirmed")
            self.assertEqual(
                state["confirmations"][0]["action"],
                "confirm requirement REQ-001 and persist listed knowledge",
            )
            self.assertIn(written[0].as_posix(), state["knowledge_plan"]["evidence"])

    def test_confirm_lists_the_page_in_its_domain_index(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            domain = root / "knowledge/sample-project/business-rules"
            domain.mkdir()
            (domain / "_index.md").write_text(
                "---\nid: business-rules-index\ntitle: Business Rules\ntype: index\n"
                "confidence: confirmed\n---\n\n# Business Rules\n",
                encoding="utf-8",
            )
            record(root, proposal)

            confirm_proposals(
                root=root,
                profile=PROFILE,
                run_id="demo",
                source_artifact="REQ-001",
                confirmed_by="user",
            )

            body = (domain / "_index.md").read_text(encoding="utf-8")
            self.assertIn("order-timeout.md", body)
            backlinks = root / "knowledge/sample-project/backlinks.md"
            self.assertTrue(backlinks.is_file())
            report = knowledge.check_backlinks(
                root=root, knowledge_root=PROFILE["knowledge"]["root"]
            )
            self.assertTrue(report.ok, report.detail)

    def test_domain_index_gains_a_row_in_its_behaviour_table(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            domain = root / "knowledge/sample-project/business-rules"
            domain.mkdir()
            (domain / "_index.md").write_text(
                "---\nid: business-rules-index\ntitle: Business Rules\ntype: index\n"
                "confidence: confirmed\n---\n\n# Business Rules\n\n"
                "## 业务行为清单\n\n"
                "| 业务行为 | 页面 | 置信度 | 最后核对 |\n"
                "| --- | --- | --- | --- |\n"
                "| 待补充 | — | — | — |\n\n"
                "## 维护人\n\n- 待指定\n",
                encoding="utf-8",
            )
            record(root, proposal)

            confirm_proposals(
                root=root,
                profile=PROFILE,
                run_id="demo",
                source_artifact="REQ-001",
                confirmed_by="user",
            )

            body = (domain / "_index.md").read_text(encoding="utf-8")
            table = body.split("## 业务行为清单", 1)[1].split("## ", 1)[0]
            self.assertIn("| Order timeout | [order-timeout.md](order-timeout.md) | confirmed |", table)
            self.assertNotIn("| 待补充", table)
            self.assertTrue(body.rstrip().endswith("- 待指定"))

    def test_proposal_may_name_the_source_with_a_revision(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            proposal.write_text(
                proposal.read_text(encoding="utf-8").replace(
                    "source_artifact: REQ-001", "source_artifact: REQ-001@1"
                ),
                encoding="utf-8",
            )
            record(root, proposal)

            created = confirm_proposals(
                root=root,
                profile=PROFILE,
                run_id="demo",
                source_artifact="REQ-001",
                confirmed_by="user",
            )

            page = created[0] if created[0].is_absolute() else root / created[0]
            body = page.read_text(encoding="utf-8")
            self.assertIn("locator: run-state:demo#REQ-001@1", body)

    def test_record_refuses_a_proposal_outside_the_knowledge_root(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            proposal.write_text(
                proposal.read_text(encoding="utf-8").replace(
                    "path: knowledge/sample-project/business-rules/order-timeout.md",
                    "path: domains/general/order-timeout.md",
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(Exception, "must stay under knowledge/sample-project"):
                record(root, proposal, profile=PROFILE)

    def test_confirmation_requires_requirement_gate_pass(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root, source_status="pending")
            record(root, proposal)

            with self.assertRaisesRegex(KnowledgeError, "has not passed"):
                confirm_proposals(
                    root=root,
                    profile=PROFILE,
                    run_id="demo",
                    source_artifact="REQ-001",
                    confirmed_by="user",
                )

            self.assertFalse(
                (root / "knowledge/sample-project/business-rules/order-timeout.md").exists()
            )

    def test_confirmation_never_overwrites_existing_knowledge(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            record(root, proposal)
            target = root / "knowledge/sample-project/business-rules/order-timeout.md"
            target.parent.mkdir(parents=True)
            target.write_text("existing knowledge\n", encoding="utf-8")

            with self.assertRaisesRegex(KnowledgeError, "record the proposal with intent: revise"):
                confirm_proposals(
                    root=root,
                    profile=PROFILE,
                    run_id="demo",
                    source_artifact="REQ-001",
                    confirmed_by="user",
                )

            self.assertEqual(target.read_text(encoding="utf-8"), "existing knowledge\n")

    def test_revise_updates_a_page_and_keeps_the_previous_body(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            record(root, proposal)
            confirm_proposals(
                root=root,
                profile=PROFILE,
                run_id="demo",
                source_artifact="REQ-001",
                confirmed_by="user",
            )
            page = root / "knowledge/sample-project/business-rules/order-timeout.md"
            revision = "sha256:" + hashlib.sha256(page.read_bytes()).hexdigest()

            revise = root / "outputs/shop-platform/runs/demo/order-timeout-revise.yaml"
            revise.write_text(
                proposal.read_text(encoding="utf-8").replace(
                    "content: Orders expire after the configured timeout.\n",
                    "content: Orders expire after the configured timeout; a refund keeps "
                    "the original order open.\n",
                ).replace(
                    "source_artifact: REQ-001\n"
                    "source_artifact: REQ-001\n",
                    "source_artifact: REQ-001\n",
                ).replace(
                    "source_artifact: REQ-001\n",
                    f"source_artifact: REQ-001\nintent: revise\ntarget_revision: {revision}\n",
                ),
                encoding="utf-8",
            )
            record(root, revise)
            confirm_proposals(
                root=root,
                profile=PROFILE,
                run_id="demo",
                source_artifact="REQ-001",
                confirmed_by="user",
            )

            body = page.read_text(encoding="utf-8")
            self.assertIn("a refund keeps the original order open", body)
            history = root / "knowledge/sample-project/.history"
            self.assertEqual(len(list(history.iterdir())), 1)
            self.assertIn("Orders expire after the configured timeout.\n", next(history.iterdir()).read_text(encoding="utf-8"))
            self.assertIn("sources:", body)

    def test_revise_refuses_a_page_that_changed_after_the_proposal(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            record(root, proposal)
            confirm_proposals(
                root=root,
                profile=PROFILE,
                run_id="demo",
                source_artifact="REQ-001",
                confirmed_by="user",
            )
            page = root / "knowledge/sample-project/business-rules/order-timeout.md"
            page.write_text(page.read_text(encoding="utf-8") + "\nedited by hand\n", encoding="utf-8")
            stale = "sha256:" + hashlib.sha256(b"something else").hexdigest()

            revise = root / "outputs/shop-platform/runs/demo/order-timeout-revise.yaml"
            revise.write_text(
                proposal.read_text(encoding="utf-8")
                .replace("content: Orders expire after the configured timeout.\n", "content: newer rule\n")
                .replace(
                    "source_artifact: REQ-001\n",
                    f"source_artifact: REQ-001\nintent: revise\ntarget_revision: {stale}\n",
                ),
                encoding="utf-8",
            )
            record(root, revise)

            with self.assertRaisesRegex(KnowledgeError, "changed since the proposal"):
                confirm_proposals(
                    root=root,
                    profile=PROFILE,
                    run_id="demo",
                    source_artifact="REQ-001",
                    confirmed_by="user",
                )

    def test_bug_source_requires_a_passed_execution_record(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            state_path = run_state_path(root, "demo")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["artifacts"] = [
                {
                    "id": "BUG-REPORT-001",
                    "type": "bug_report",
                    "path": "outputs/sample/bug-report.md",
                    "producer_phase": "Optional Bug Report",
                    "source_artifacts": [],
                    "validation": {"status": "passed"},
                }
            ]
            state_path.write_text(json.dumps(state), encoding="utf-8")
            proposal.write_text(
                proposal.read_text(encoding="utf-8").replace("source_artifact: REQ-001", "source_artifact: BUG-REPORT-001"),
                encoding="utf-8",
            )
            record(root, proposal)

            with self.assertRaisesRegex(KnowledgeError, "needs a passed execution_record"):
                confirm_proposals(
                    root=root,
                    profile=PROFILE,
                    run_id="demo",
                    source_artifact="BUG-REPORT-001",
                    confirmed_by="user",
                )

    def test_change_scope_source_needs_the_execution_too(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            state_path = run_state_path(root, "demo")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["artifacts"] = [
                {
                    "id": "CHANGE-001",
                    "type": "change_scope",
                    "path": "outputs/sample/change-scope.md",
                    "producer_phase": "Change Scope",
                    "source_artifacts": [],
                    "validation": {"status": "passed"},
                }
            ]
            state["phase"] = "Change Scope"
            state_path.write_text(json.dumps(state), encoding="utf-8")
            proposal.write_text(
                proposal.read_text(encoding="utf-8").replace(
                    "source_artifact: REQ-001", "source_artifact: CHANGE-001"
                ),
                encoding="utf-8",
            )
            record(root, proposal)

            with self.assertRaisesRegex(KnowledgeError, "needs a passed execution_record"):
                confirm_proposals(
                    root=root,
                    profile=PROFILE,
                    run_id="demo",
                    source_artifact="CHANGE-001",
                    confirmed_by="user",
                )

    def test_bug_source_confirms_once_the_execution_passed(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            state_path = run_state_path(root, "demo")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["artifacts"] = [
                {
                    "id": "BUG-REPORT-001",
                    "type": "bug_report",
                    "path": "outputs/sample/bug-report.md",
                    "producer_phase": "Optional Bug Report",
                    "source_artifacts": [],
                    "validation": {"status": "passed"},
                },
                {
                    "id": "EXEC-001",
                    "type": "execution_record",
                    "path": "outputs/sample/execution-record.md",
                    "producer_phase": "Execution",
                    "source_artifacts": [],
                    "validation": {"status": "passed"},
                },
            ]
            state["phase"] = "Execution"
            state_path.write_text(json.dumps(state), encoding="utf-8")
            proposal.write_text(
                proposal.read_text(encoding="utf-8").replace("source_artifact: REQ-001", "source_artifact: BUG-REPORT-001"),
                encoding="utf-8",
            )
            record(root, proposal)

            created = confirm_proposals(
                root=root,
                profile=PROFILE,
                run_id="demo",
                source_artifact="BUG-REPORT-001",
                confirmed_by="user",
            )

            body = (created[0] if created[0].is_absolute() else root / created[0]).read_text(encoding="utf-8")
            self.assertIn("locator: run-state:demo#BUG-REPORT-001@1", body)

    def test_proposal_must_stay_under_profile_knowledge_root(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            content = proposal.read_text(encoding="utf-8").replace(
                "knowledge/sample-project/business-rules/order-timeout.md",
                "knowledge/another-project/order-timeout.md",
            )
            proposal.write_text(content, encoding="utf-8")
            record(root, proposal)

            with self.assertRaisesRegex(KnowledgeError, "must stay under"):
                confirm_proposals(
                    root=root,
                    profile=PROFILE,
                    run_id="demo",
                    source_artifact="REQ-001",
                    confirmed_by="user",
                )

    def test_cli_previews_before_explicit_confirmation(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            proposal = prepare_run(root)
            record(root, proposal)
            profile_path = root / "project.yaml"
            profile_path.write_text(
                yaml.safe_dump(PROFILE, sort_keys=False), encoding="utf-8"
            )

            preview = StringIO()
            with redirect_stdout(preview):
                preview_status = main(
                    [
                        "knowledge",
                        "--root",
                        str(root),
                        "--project",
                        "project.yaml",
                        "--run-id",
                        "demo",
                        "--source-artifact",
                        "REQ-001",
                    ]
                )
            self.assertEqual(preview_status, 0)
            self.assertIn("PROPOSED knowledge/sample-project", preview.getvalue())
            self.assertFalse(
                (root / "knowledge/sample-project/business-rules/order-timeout.md").exists()
            )

            confirmed = StringIO()
            with redirect_stdout(confirmed):
                confirm_status = main(
                    [
                        "knowledge",
                        "--root",
                        str(root),
                        "--project",
                        "project.yaml",
                        "--run-id",
                        "demo",
                        "--source-artifact",
                        "REQ-001",
                        "--confirm",
                    ]
                )
            self.assertEqual(confirm_status, 0)
            self.assertIn("OK confirmed knowledge", confirmed.getvalue())


class KnowledgeOwnershipTests(unittest.TestCase):
    def test_confirm_refuses_a_run_owned_by_another_project(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            record(root, prepare_run(root))
            other = deepcopy(PROFILE)
            other["project"]["id"] = "other-project"

            with self.assertRaisesRegex(
                KnowledgeError, "belongs to project sample-project, not other-project"
            ):
                confirm_proposals(
                    root=root,
                    profile=other,
                    run_id="demo",
                    source_artifact="REQ-001",
                    confirmed_by="user",
                )
            self.assertFalse(
                (root / "knowledge/sample-project/business-rules/order-timeout.md").exists()
            )

    def test_confirm_holds_the_run_lock_while_it_writes(self) -> None:
        import threading

        from tools.jsonio import LockTimeoutError, file_lock

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            record(root, prepare_run(root))
            state_path = run_state_path(root, "demo")
            index_path = root / PROFILE["knowledge"]["index"]
            replace = knowledge._replace_file
            writing = threading.Event()
            release = threading.Event()
            failures: list[BaseException] = []

            def pause_on_index(path: Path, content: bytes) -> None:
                if Path(path).resolve() == index_path.resolve():
                    writing.set()
                    release.wait(5)
                replace(path, content)

            def confirm() -> None:
                try:
                    confirm_proposals(
                        root=root,
                        profile=PROFILE,
                        run_id="demo",
                        source_artifact="REQ-001",
                        confirmed_by="user",
                    )
                except BaseException as exc:  # noqa: BLE001 - reported below
                    failures.append(exc)

            with patch("tools.knowledge._replace_file", side_effect=pause_on_index):
                worker = threading.Thread(target=confirm)
                worker.start()
                self.assertTrue(writing.wait(5), "confirm never reached its write phase")
                try:
                    with self.assertRaises(LockTimeoutError):
                        with file_lock(state_path, timeout=0.2):
                            self.fail("the run lock was free while confirm was writing")
                finally:
                    release.set()
                worker.join(10)

            self.assertFalse(worker.is_alive())
            self.assertEqual(failures, [])
            self.assertTrue(
                (root / "knowledge/sample-project/business-rules/order-timeout.md").is_file()
            )


if __name__ == "__main__":
    unittest.main()
