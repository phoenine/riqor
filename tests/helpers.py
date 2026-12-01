"""Shared helpers for agent-next unit tests."""

from __future__ import annotations

import importlib.util
import re
import sys
from argparse import Namespace
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"


def load_tool(name: str):
    path = TOOLS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def write_template_artifact(
    *,
    template: str,
    destination: Path,
    artifact_id: str,
    producer_phase: str,
) -> Path:
    copy_template = load_tool("copy_template")
    path, _registered = copy_template.create_artifact(
        Namespace(
            run_id="demo",
            runs_root=destination.parent / ".runs",
            templates_root=ROOT / "templates",
            template=template,
            destination=destination,
            producer_phase=producer_phase,
            artifact_id=artifact_id,
            source_artifact=[],
            evidence=[],
            validation_status="pending",
            overwrite=True,
            allow_external_destination_for_tests=True,
        )
    )
    content = path.read_text(encoding="utf-8")
    content = re.sub(r"<[^>\n]+>", "completed", content)
    content = content.replace("TBD", "completed").replace("XXX", "001")
    if template == "requirement-spec":
        content = content.replace(
            "**依据**：completed · completed · completed",
            "**依据**：明确来源 · 已确认 · PRD §1",
        )
    if template == "risk-analysis":
        content = content.replace(
            "**Risk Type**：completed", "**Risk Type**：functional"
        ).replace("**状态**：completed", "**状态**：pending_validation").replace(
            "**等级**：completed", "**等级**：P2"
        )
    if template == "test-points":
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
    return path


def run_state_path(root, run_id):
    """Resolve a run's state file in either layout (project workspace or legacy)."""

    from tools.paths import resolve_run_dir

    path = resolve_run_dir(root, run_id)
    if path is None:
        raise AssertionError(f"run {run_id} does not exist under {root}")
    return path / "state.json"


def seed_automation_repository(
    root: Path,
    project_id: str,
    *,
    suffix: str = "api-test",
    capability: str = "api",
    integration: str = "api_automation",
    skill: str = "pytest-yaml-api",
) -> dict:
    """Declare an automation repository in a profile the way a user would.

    The preset shortcut was removed so that project knowledge lives only in the
    profile; this helper keeps the tests that need one reading like that.
    """
    profile_path = Path(root) / "config" / f"{project_id}.yaml"
    profile = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    repository_id = f"{project_id}-{suffix}"
    profile["repositories"]["automation"].append(
        {
            "id": repository_id,
            "path": f"outputs/{project_id}/repositories/automation/{repository_id}",
            "capabilities": [capability],
        }
    )
    profile.setdefault("integrations", {})[integration] = {
        "skill": skill,
        "config": {"runtime_url": "https://example.invalid/automation.git", "runtime_revision": "957edc6672ef18d3c06fb5b34f3089fcf548640c"},
    }
    profile_path.write_text(
        yaml.safe_dump(profile, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return profile
