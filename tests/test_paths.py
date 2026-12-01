import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from helpers import ROOT, load_tool

paths = load_tool("paths")


class PathsTests(unittest.TestCase):
    def test_resolve_strips_legacy_prefix(self):
        resolved = paths.resolve_repo_path("README.md")
        self.assertEqual(resolved, ROOT / "README.md")
        self.assertTrue(resolved.exists())
        legacy = paths.resolve_repo_path("agent-next/README.md")
        self.assertEqual(legacy, resolved)

    def test_resolve_plain_relative(self):
        resolved = paths.resolve_repo_path("config/project.example.yaml")
        self.assertEqual(resolved, ROOT / "config" / "project.example.yaml")

    def test_as_repo_path(self):
        self.assertEqual(
            paths.as_repo_path(ROOT / "skills" / "agent-next" / "SKILL.md"),
            "skills/agent-next/SKILL.md",
        )
        self.assertEqual(
            paths.as_repo_path("knowledge/.gitkeep"),
            "knowledge/.gitkeep",
        )
        self.assertEqual(
            paths.as_repo_path("agent-next/knowledge/.gitkeep"),
            "knowledge/.gitkeep",
        )
        self.assertEqual(
            paths.as_repo_path("agent-next/workflows/feature-quality/README.md"),
            "workflows/feature-quality/README.md",
        )

    def test_managed_repo_path_rejects_absolute_and_parent_escape(self):
        with self.assertRaisesRegex(ValueError, "repo-relative under outputs"):
            paths.resolve_managed_repo_path("/tmp/out.md", "outputs")
        with self.assertRaisesRegex(ValueError, "stay under outputs"):
            paths.resolve_managed_repo_path("outputs/../README.md", "outputs")

    def test_run_id_must_be_one_path_segment(self):
        self.assertEqual(paths.require_safe_run_id("demo"), "demo")
        with self.assertRaisesRegex(ValueError, "safe single path segment"):
            paths.require_safe_run_id("../../escaped")
        with self.assertRaisesRegex(ValueError, "safe single path segment"):
            paths.require_safe_run_id("..")

    def test_two_projects_cannot_share_a_run_id(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for project in ("alpha", "beta"):
                run = root / "outputs" / project / "runs" / "same"
                run.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "more than one project"):
                paths.resolve_run_dir(root, "same")
            self.assertIsNone(paths.resolve_run_dir(root, "missing"))

    def test_nested_artifacts_root_still_resolves_its_runs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "releases" / "2026-q4" / "alpha" / "runs" / "demo"
            run.mkdir(parents=True)
            workspace = paths.project_workspace(
                root, "alpha", {"artifacts": {"root": "releases/2026-q4"}}
            )
            self.assertEqual(workspace, root / "releases" / "2026-q4" / "alpha")
            self.assertEqual(paths.resolve_run_dir(root, "demo"), run)

    def test_managed_repo_path_accepts_output_path(self):
        self.assertEqual(
            paths.resolve_managed_repo_path("outputs/shop-platform/demo.md", "outputs"),
            paths.AGENT_NEXT_ROOT / "outputs/shop-platform/demo.md",
        )

    def test_workspace_for_derives_every_directory(self):
        profile = {"project": {"id": "alpha"}, "artifacts": {"root": "releases/2026-q4"}}
        workspace = paths.workspace_for(Path("/repo"), profile)
        self.assertEqual(workspace.base, Path("releases/2026-q4/alpha"))
        self.assertEqual(workspace.runs, Path("releases/2026-q4/alpha/runs"))
        self.assertEqual(workspace.knowledge, Path("releases/2026-q4/alpha/knowledge"))
        self.assertEqual(
            workspace.repositories, Path("releases/2026-q4/alpha/repositories")
        )
        self.assertEqual(workspace.env_file, Path("releases/2026-q4/alpha/.env"))

    def test_workspace_never_doubles_the_project_id(self):
        profile = {"project": {"id": "alpha"}, "artifacts": {"root": "outputs/alpha"}}
        self.assertEqual(paths.workspace_relative("alpha", profile), Path("outputs/alpha"))
        self.assertEqual(
            paths.workspace_relative("beta", profile), Path("outputs/alpha/beta")
        )


if __name__ == "__main__":
    unittest.main()
