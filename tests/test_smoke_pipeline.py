"""One end-to-end pass over the shipped example, from input to published artifact.

This is the guard rail for the cross-cutting layer: workspace layout, run
access, stage gates, artifact manifests, and doctor all have to agree for it to
pass. It runs as part of the normal unit suite, so a checkout has the same
coverage CI does.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.cli import main

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "config/project.example.yaml"
PROJECT = "shop-platform"
RUN = "smoke"


def run_cli(root: Path, *args: str) -> int:
    return main([*args, "--root", str(root)])


def complete_requirement_spec(path: Path) -> None:
    content = path.read_text(encoding="utf-8")
    content = re.sub(r"<[^>\n]+>", "completed", content)
    content = content.replace("TBD", "completed").replace("XXX", "001")
    content = content.replace(
        "**依据**：completed · completed · completed",
        "**依据**：明确来源 · 已确认 · PRD §1",
    )
    path.write_text(content + "\nSmoke test content.\n", encoding="utf-8")


class PipelineSmokeTests(unittest.TestCase):
    def test_shop_platform_example_reaches_a_published_spec(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("schemas", "skills", "templates", "workflows", "examples", "config"):
                shutil.copytree(ROOT / name, root / name)

            self.assertEqual(
                run_cli(
                    root,
                    "register",
                    "--project",
                    PROFILE,
                    "--artifact-id",
                    "PRD-checkout-001",
                    "--type",
                    "prd",
                    "--scope",
                    "checkout",
                    "--content",
                    "examples/shop-platform/docs/checkout-prd.md",
                    "--track",
                    "backend",
                    "--ready",
                ),
                0,
            )
            self.assertEqual(
                run_cli(
                    root,
                    "run",
                    "--project",
                    PROFILE,
                    "--workflow",
                    "feature-quality",
                    "--capability",
                    "feature-intake",
                    "--run-id",
                    RUN,
                    "--track",
                    "backend",
                    "--goal",
                    "requirement_spec",
                ),
                0,
            )
            self.assertEqual(
                run_cli(
                    root,
                    "record",
                    "--run-id",
                    RUN,
                    "--knowledge-plan-status",
                    "not_needed",
                    "--note",
                    "intake_input:PRD-checkout-001",
                    "--note",
                    "knowledge_not_applicable:the demo library is empty",
                ),
                0,
            )
            self.assertEqual(
                run_cli(root, "gate", "--project", PROFILE, "--run-id", RUN),
                0,
            )

            self.assertEqual(
                run_cli(
                    root,
                    "run",
                    "--project",
                    PROFILE,
                    "--workflow",
                    "feature-quality",
                    "--capability",
                    "requirement-specification",
                    "--run-id",
                    RUN,
                    "--track",
                    "backend",
                ),
                0,
            )
            self.assertEqual(
                run_cli(
                    root,
                    "scaffold",
                    "--project",
                    PROFILE,
                    "--workflow",
                    "feature-quality",
                    "--capability",
                    "requirement-specification",
                    "--scope",
                    "checkout",
                    "--artifact-id",
                    "REQ-checkout-001",
                    "--source-artifact",
                    "PRD-checkout-001@1",
                    "--run-id",
                    RUN,
                    "--track",
                    "backend",
                ),
                0,
            )

            spec = root / f"outputs/{PROJECT}/features/checkout/requirement-spec.md"
            self.assertTrue(spec.is_file(), spec)
            complete_requirement_spec(spec)

            self.assertEqual(
                run_cli(
                    root,
                    "gate",
                    "--project",
                    PROFILE,
                    "--run-id",
                    RUN,
                    "--artifact-id",
                    "REQ-checkout-001",
                    "--mark-ready",
                ),
                0,
            )

            state = json.loads(
                (root / f"outputs/{PROJECT}/runs/{RUN}/state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(state["phase"], "Requirement Specification")
            self.assertGreaterEqual(len(state["gate_results"]), 2)
            self.assertTrue(
                all(gate["status"] == "passed" for gate in state["gate_results"]),
                state["gate_results"],
            )
            artifact = next(item for item in state["artifacts"] if item["id"] == "REQ-checkout-001")
            self.assertEqual(artifact["validation"]["status"], "passed")

            manifest = json.loads(
                (root / f"outputs/{PROJECT}/runs/{RUN}/artifacts/REQ-checkout-001.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(manifest["status"], "ready")
            self.assertEqual(manifest["validation"]["status"], "passed")
            self.assertEqual(manifest["source_artifacts"], ["PRD-checkout-001@1"])

            self.assertEqual(run_cli(root, "doctor", "--project", PROFILE), 0)


if __name__ == "__main__":
    unittest.main()
