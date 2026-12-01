from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT
from tools import contracts, inventory, registration
from tools.artifacts import gate_artifact


class RegistrationTests(unittest.TestCase):
    def _profile(self) -> dict:
        return contracts.load_yaml(ROOT / "config/project.example.yaml")

    def test_untracked_profile_registers_artifacts_without_tracks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = root / "docs" / "prd.md"
            content.parent.mkdir()
            content.write_text("# PRD\n", encoding="utf-8")
            profile = self._profile()
            profile["project"].pop("tracks")
            profile["project"].pop("default_track")
            result = registration.register_existing_artifact(
                root=root,
                profile=profile,
                artifact_id="PRD-001",
                artifact_type="prd",
                scope_id="checkout",
                content_path=Path("docs/prd.md"),
                tracks=[],
                ready=True,
            )
            metadata = json.loads((root / result.manifest_path).read_text(encoding="utf-8"))
            self.assertEqual(metadata["tracks"], [])

            profile["project"]["tracks"] = ["web"]
            with self.assertRaisesRegex(
                registration.RegistrationError, "artifact tracks must be non-empty"
            ):
                registration.register_existing_artifact(
                    root=root,
                    profile=profile,
                    artifact_id="PRD-002",
                    artifact_type="prd",
                    scope_id="checkout",
                    content_path=Path("docs/prd.md"),
                    tracks=[],
                    ready=True,
                )

    def test_revise_publishes_a_new_revision_of_a_registered_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = root / "docs" / "prd.md"
            content.parent.mkdir()
            content.write_text("# PRD\n", encoding="utf-8")
            profile = self._profile()
            kwargs = dict(
                root=root,
                profile=profile,
                artifact_id="PRD-001",
                artifact_type="prd",
                scope_id="checkout",
                content_path=Path("docs/prd.md"),
                tracks=["web"],
                ready=True,
            )
            first = registration.register_existing_artifact(**kwargs)
            self.assertTrue((root / first.manifest_path).is_file())

            with self.assertRaisesRegex(
                registration.RegistrationError, "pass --revise"
            ):
                registration.register_existing_artifact(**kwargs)

            content.write_text("# PRD\n\n## Added\nmore\n", encoding="utf-8")
            second = registration.register_existing_artifact(**kwargs, revise=True)
            metadata = json.loads((root / second.manifest_path).read_text(encoding="utf-8"))
            self.assertEqual(metadata["revision"], 2)
            self.assertEqual(metadata["status"], "ready")
            self.assertEqual(metadata["content_sha256"], hashlib.sha256(content.read_bytes()).hexdigest())

    def test_registers_existing_file_as_ready_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = root / "docs" / "release-baseline.md"
            content.parent.mkdir()
            content.write_text("# Release baseline\n", encoding="utf-8")
            profile = self._profile()

            result = registration.register_existing_artifact(
                root=root,
                profile=profile,
                artifact_id="BASELINE-checkout-001",
                artifact_type="release_baseline",
                scope_id="checkout-release",
                content_path=Path("docs/release-baseline.md"),
                tracks=["web", "backend"],
                ready=True,
            )

            self.assertEqual(
                result.manifest_path,
                Path(
                    "outputs/shop-platform/runs/import-shop-platform/artifacts/"
                    "BASELINE-checkout-001.json"
                ),
            )
            report = inventory.load_inventory(root, profile)
            self.assertTrue(report.ok)
            self.assertEqual(report.records[0].artifact_type, "release_baseline")
            self.assertEqual(report.records[0].effective_status, "ready")
            self.assertRegex(
                report.records[0].metadata["content_sha256"], r"^[a-f0-9]{64}$"
            )

    def test_ready_registration_validates_managed_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = root / "docs" / "risk.md"
            content.parent.mkdir()
            content.write_text("# Risk\n\nNothing to see here.\n", encoding="utf-8")

            with self.assertRaises(registration.RegistrationError) as caught:
                registration.register_existing_artifact(
                    root=root,
                    profile=self._profile(),
                    artifact_id="RISK-checkout-001",
                    artifact_type="risk_analysis",
                    scope_id="checkout",
                    content_path=Path("docs/risk.md"),
                    tracks=["web", "backend"],
                    ready=True,
                )

            self.assertIn("content is not ready", str(caught.exception))

    def test_draft_external_input_can_be_marked_ready_after_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = root / "docs" / "release-baseline.md"
            content.parent.mkdir()
            content.write_text("# Release baseline\n", encoding="utf-8")
            profile = self._profile()
            registration.register_existing_artifact(
                root=root,
                profile=profile,
                artifact_id="BASELINE-checkout-001",
                artifact_type="release_baseline",
                scope_id="checkout-release",
                content_path=Path("docs/release-baseline.md"),
                tracks=["web", "backend"],
            )

            result = gate_artifact(
                root=root,
                profile=profile,
                artifact_id="BASELINE-checkout-001",
                mark_ready=True,
            )

            self.assertTrue(result.passed)
            self.assertTrue(result.marked_ready)
            self.assertEqual(
                inventory.load_inventory(root, profile).records[0].effective_status,
                "ready",
            )

    def test_rejects_content_outside_repository(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            root = Path(tmp)
            content = Path(outside) / "baseline.md"
            content.write_text("# Release baseline\n", encoding="utf-8")

            with self.assertRaisesRegex(registration.RegistrationError, "inside the repository"):
                registration.register_existing_artifact(
                    root=root,
                    profile=self._profile(),
                    artifact_id="BASELINE-checkout-001",
                    artifact_type="release_baseline",
                    scope_id="checkout-release",
                    content_path=content,
                    tracks=["backend"],
                )
