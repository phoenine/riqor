from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.cli import main
from tools.bootstrap import _env_template_text
from tools.environment import (
    PROJECT_ENV_GROUPS,
    TOOL_ENV_GROUPS,
    EnvironmentFileError,
    environment_group_status,
    environment_files,
    load_project_environment,
)


ROOT = Path(__file__).resolve().parents[1]


class EnvironmentTests(unittest.TestCase):
    def test_loads_dotenv_without_overriding_process_environment(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".env").write_text(
                "# local values\n"
                "ZENTAO_BASE_URL=https://local.example\n"
                "export ZENTAO_USERNAME='local user'\n"
                "ZENTAO_PASSWORD=local#password\n"
                "ZENTAO_API_TOKEN=local-token # comment\n",
                encoding="utf-8",
            )
            environment = {"ZENTAO_USERNAME": "from-process"}

            loaded = load_project_environment(root, environ=environment)

        self.assertEqual(environment["ZENTAO_BASE_URL"], "https://local.example")
        self.assertEqual(environment["ZENTAO_USERNAME"], "from-process")
        self.assertEqual(environment["ZENTAO_PASSWORD"], "local#password")
        self.assertEqual(environment["ZENTAO_API_TOKEN"], "local-token")
        self.assertNotIn("ZENTAO_USERNAME", loaded)

    def test_missing_file_is_optional_and_malformed_file_fails_closed(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(load_project_environment(root, environ={}), [])
            (root / ".env").write_text("NOT AN ASSIGNMENT\n", encoding="utf-8")
            with self.assertRaisesRegex(EnvironmentFileError, r"line 1"):
                load_project_environment(root, environ={})

    def test_project_dotenv_overrides_the_shared_dotenv(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".env").write_text(
                "TEST_SERVER_BASE_URL=https://shared.example\n"
                "TEST_SERVER_SSH_USER=shared-user\n",
                encoding="utf-8",
            )
            project_env = root / "outputs/demo/.env"
            project_env.parent.mkdir(parents=True)
            project_env.write_text(
                "TEST_SERVER_BASE_URL=https://demo.example\n",
                encoding="utf-8",
            )
            environment = {"TEST_SERVER_SSH_USER": "from-process"}

            files = environment_files(root, project="demo")
            loaded = load_project_environment(
                root, environ=environment, project="demo"
            )

        self.assertEqual(
            [path.relative_to(root).as_posix() for path in files],
            ["outputs/demo/.env", ".env"],
        )
        self.assertEqual(environment["TEST_SERVER_BASE_URL"], "https://demo.example")
        self.assertEqual(environment["TEST_SERVER_SSH_USER"], "from-process")
        self.assertIn("TEST_SERVER_BASE_URL", loaded)
        self.assertNotIn("TEST_SERVER_SSH_USER", loaded)

    def test_malformed_project_dotenv_names_its_file(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            project_env = root / "outputs/demo/.env"
            project_env.parent.mkdir(parents=True)
            project_env.write_text("BROKEN\n", encoding="utf-8")
            with self.assertRaisesRegex(EnvironmentFileError, r"\.env line 1"):
                load_project_environment(root, environ={}, project="demo")

    def test_example_declares_every_supported_variable(self) -> None:
        example_environment: dict[str, str] = {}
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".env").write_text(
                (ROOT / ".env.example").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            load_project_environment(root, environ=example_environment)

        expected = {name for variables in TOOL_ENV_GROUPS.values() for name in variables}
        self.assertEqual(set(example_environment), expected)

    def test_project_template_declares_the_project_scoped_variables(self) -> None:
        body = _env_template_text("demo")
        declared = {
            line.split("=", 1)[0]
            for line in body.splitlines()
            if line and not line.startswith("#")
        }
        expected = {name for variables in PROJECT_ENV_GROUPS.values() for name in variables}
        self.assertEqual(declared, expected)
        # Shared tool credentials never appear in the project template.
        self.assertNotIn("ZENTAO_BASE_URL", body)

    def test_group_status_and_cli_never_print_values(self) -> None:
        status = environment_group_status(
            "ZENTAO",
            environ={
                "ZENTAO_BASE_URL": "https://private.example",
                "ZENTAO_USERNAME": "sensitive",
            },
        )
        self.assertIn(("ZENTAO_BASE_URL", True), status)
        self.assertIn(("ZENTAO_PASSWORD", False), status)

        with TemporaryDirectory() as temporary, patch.dict("os.environ", {}, clear=True):
            root = Path(temporary)
            (root / ".env").write_text(
                "ZENTAO_BASE_URL=https://private.example\nZENTAO_USERNAME=sensitive\n",
                encoding="utf-8",
            )
            output = StringIO()
            with redirect_stdout(output):
                exit_code = main(["env", "--group", "ZENTAO", "--root", str(root)])

        rendered = output.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("SET ZENTAO_BASE_URL", rendered)
        self.assertIn("EMPTY ZENTAO_PASSWORD", rendered)
        self.assertNotIn("private.example", rendered)
        self.assertNotIn("sensitive", rendered)

    def test_cli_loads_the_project_layer_and_names_its_sources(self) -> None:
        with TemporaryDirectory() as temporary, patch.dict("os.environ", {}, clear=True):
            root = Path(temporary)
            (root / ".env").write_text(
                "ZENTAO_BASE_URL=https://shared.example\n", encoding="utf-8"
            )
            project_env = root / "outputs/demo/.env"
            project_env.parent.mkdir(parents=True)
            project_env.write_text(
                "ZENTAO_BASE_URL=https://demo.example\nZENTAO_USERNAME=secret\n",
                encoding="utf-8",
            )
            output = StringIO()
            with redirect_stdout(output):
                exit_code = main(
                    [
                        "env",
                        "--root",
                        str(root),
                        "--project",
                        "demo",
                        "--group",
                        "ZENTAO",
                    ]
                )

        rendered = output.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("SOURCE outputs/demo/.env", rendered)
        self.assertIn("SOURCE .env", rendered)
        self.assertIn("SET ZENTAO_BASE_URL", rendered)
        self.assertIn("SET ZENTAO_USERNAME", rendered)
        self.assertNotIn("demo.example", rendered)
        self.assertNotIn("secret", rendered)

    def test_git_ignores_local_env_but_tracks_example(self) -> None:
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".env\n", ignore)
        self.assertIn("!.env.example", ignore)
        self.assertIn("outputs/*\n", ignore)
        self.assertNotIn("config/*.env", ignore)


if __name__ == "__main__":
    unittest.main()


class DeclaredEnvTests(unittest.TestCase):
    def test_declared_keys_follow_the_file_order_and_skip_comments(self):
        from tools.environment import declared_env_keys

        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".env.example").write_text(
                "# comment\n\nFOO=1\nBAR=\nFOO=2\nBAZ=3\n", encoding="utf-8"
            )
            self.assertEqual(declared_env_keys(root), ["FOO", "BAR", "BAZ"])

    def test_cli_env_declared_lists_set_and_empty_keys(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".env.example").write_text("DEMO_URL=\nDEMO_TOKEN=\n", encoding="utf-8")
            (root / ".env").write_text("DEMO_URL=http://demo\n", encoding="utf-8")
            buffer = StringIO()
            with redirect_stdout(buffer):
                self.assertEqual(main(["env", "--declared", "--root", str(root)]), 0)
            output = buffer.getvalue()
            self.assertIn("SOURCE .env.example", output)
            self.assertIn("SET DEMO_URL", output)
            self.assertIn("EMPTY DEMO_TOKEN", output)


class DiscoveryTests(unittest.TestCase):
    def test_unknown_prefix_becomes_its_own_group(self):
        from tools.environment import discover_groups

        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".env").write_text("GITHUB_TOKEN=t\nJIRA_BASE_URL=https://jira\n", encoding="utf-8")
            groups = discover_groups(root, environ={})
            self.assertFalse(groups["GITHUB"]["known"])
            self.assertEqual(groups["GITHUB"]["names"], ["GITHUB_TOKEN"])
            self.assertEqual(groups["GITHUB"]["status"], {"GITHUB_TOKEN": True})
            self.assertIn("JIRA", groups)

    def test_example_values_do_not_count_as_configured(self):
        from tools.environment import discover_groups

        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".env.example").write_text("GITHUB_BASE_URL=https://github.example\n", encoding="utf-8")
            groups = discover_groups(root, environ={})
            self.assertEqual(groups["GITHUB_BASE_URL".split("_", 1)[0]]["status"], {"GITHUB_BASE_URL": False})
