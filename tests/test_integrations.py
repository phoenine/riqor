from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import unittest

from tools.cli import main
from tools.integrations import advise, render


class AdviceTests(unittest.TestCase):
    def test_unknown_group_in_dotenv_is_discovered(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".env").write_text("GITHUB_TOKEN=t\nGITHUB_OWNER=acme\n", encoding="utf-8")
            advice = {item.group: item for item in advise(root, environ={})}
            github = advice["GITHUB"]
            self.assertFalse(github.known)
            self.assertEqual(github.state, "CONFIGURED")
            self.assertEqual(github.names, ["GITHUB_TOKEN", "GITHUB_OWNER"])
            self.assertIn("CONFIGURED GITHUB 2/2", render(github))

    def test_skill_that_declares_the_group_becomes_the_recommendation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".env").write_text("GITHUB_TOKEN=t\n", encoding="utf-8")
            skill = root / "skills" / "github-sync"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                "---\nname: github-sync\nrequires_env: [GITHUB]\ncli: git\n---\n\n# github-sync\n",
                encoding="utf-8",
            )
            advice = {item.group: item for item in advise(root, environ={})}
            matches = advice["GITHUB"].skills
            self.assertEqual([match.skill for match in matches], ["github-sync"])
            with patch("shutil.which", return_value="/usr/bin/git"):
                advice = {item.group: item for item in advise(root, environ={})}
            self.assertIn("skill=github-sync(present)", render(advice["GITHUB"]))

    def test_known_group_reports_the_missing_keys(self):
        advice = {item.group: item for item in advise(Path("."), environ={})}
        redis = advice["REDIS"]
        self.assertEqual(redis.state, "MISSING")
        self.assertIn("REDIS_HOST", redis.missing)
        self.assertIn("MISSING REDIS 0/3", render(redis))

    def test_profiles_point_at_the_command_that_fetches_their_repositories(self):
        profiles = [
            {
                "project": {"id": "demo"},
                "repositories": {"product": [{"id": "shop"}]},
                "forge": {"env_group": "GITLAB"},
            }
        ]
        environ = {
            "GITLAB_BASE_URL": "https://gitlab.example",
            "GITLAB_PRIVATE_TOKEN": "t",
            "GITLAB_PROJECT_NAMESPACE": "beet",
            "GITLAB_USERNAME": "u",
        }
        with patch("tools.integrations.configured_project_profiles", return_value=profiles):
            advice = {item.group: item for item in advise(Path("."), environ=environ)}
        self.assertEqual(advice["GITLAB"].tools, ["repositories --project demo"])
        self.assertIn("tool=repositories --project demo", render(advice["GITLAB"]))

    def test_cli_env_advise_prints_recommendations(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".env").write_text(
                "GITLAB_BASE_URL=https://gitlab.example\n"
                "GITLAB_PRIVATE_TOKEN=t\n"
                "GITLAB_PROJECT_NAMESPACE=beet\n"
                "GITLAB_USERNAME=u\n",
                encoding="utf-8",
            )
            buffer = StringIO()
            with patch("tools.integrations.configured_project_profiles", return_value=[]):
                with redirect_stdout(buffer):
                    self.assertEqual(main(["env", "--advise", "--root", str(root)]), 0)
            output = buffer.getvalue()
            self.assertIn("SOURCE .env", output)
            self.assertIn("READY GITLAB 4/4", output)
            self.assertIn("skill=none", output)

    def test_cli_advice_uses_only_the_selected_projects_effective_environment(self):
        with TemporaryDirectory() as temp, patch.dict("os.environ", {}, clear=True):
            root = Path(temp)
            for name in ("alpha", "beta"):
                (root / "outputs" / name).mkdir(parents=True)
            (root / ".env").write_text("GITLAB_PRIVATE_TOKEN=shared\n", encoding="utf-8")
            (root / "outputs/alpha/.env").write_text(
                "GITLAB_BASE_URL=https://gitlab.example\nGITLAB_PRIVATE_TOKEN=''\n"
                "export GITHUB_TOKEN=fixture\n", encoding="utf-8",
            )
            (root / "outputs/beta/.env").write_text("GITLAB_PROJECT_NAMESPACE=other\n", encoding="utf-8")
            buffer = StringIO()
            with redirect_stdout(buffer):
                self.assertEqual(main(["env", "--project", "alpha", "--advise", "--root", str(root)]), 0)
            output = buffer.getvalue()
            self.assertIn("PARTIAL GITLAB 1/4", output)
            self.assertIn("CONFIGURED GITHUB 1/1", output)
            self.assertNotIn("fixture", output)

    def test_explicit_run_repositories_do_not_require_a_default_namespace(self):
        with TemporaryDirectory() as temp:
            result = {item.group: item for item in advise(
                Path(temp), project="demo", profile={"project": {"id": "demo"}},
                environ={"GITLAB_BASE_URL": "https://gitlab.example", "GITLAB_PRIVATE_TOKEN": "t"},
            )}["GITLAB"]
        self.assertEqual(result.state, "READY")
        self.assertEqual(result.tools, ["repositories --project demo --run-id <run-id> --repo <selection>"])


if __name__ == "__main__":
    unittest.main()
