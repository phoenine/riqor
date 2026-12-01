import base64
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools.errors import AgentNextError
from tools.repositories import (
    RepositorySyncError,
    _git_env,
    remote_location,
    repository_entries,
    sync_repositories,
)



def run(command, cwd):
    subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True)


class RemoteUrlTests(unittest.TestCase):
    def test_url_is_used_verbatim_with_a_declared_auth_header(self):
        entry = {
            "id": "app",
            "remote": {
                "url": "https://github.com/acme/app.git",
                "auth": {"token_env": "GITHUB_TOKEN", "header": "Authorization: Bearer {token}"},
            },
        }
        url, token, header = remote_location(entry, environ={"GITHUB_TOKEN": "gh"})
        self.assertEqual(url, "https://github.com/acme/app.git")
        self.assertEqual(token, "gh")
        self.assertEqual(header, "Authorization: Bearer {token}")

    def test_any_host_works_through_a_plain_url(self):
        entry = {"id": "svc", "remote": {"url": "https://git.example.test/team/svc.git"}}
        url, token, header = remote_location(entry, environ={})
        self.assertEqual(url, "https://git.example.test/team/svc.git")
        self.assertIsNone(token)
        self.assertIsNone(header)

    def test_ssh_url_needs_no_token(self):
        entry = {"id": "svc", "remote": {"url": "git@github.com:acme/svc.git"}}
        url, token, header = remote_location(entry, environ={})
        self.assertEqual(url, "git@github.com:acme/svc.git")
        self.assertIsNone(token)
        self.assertIsNone(header)

    def test_http_url_with_inline_credentials_is_rejected_without_echoing_them(self):
        entry = {"id": "svc", "remote": {"url": "https://fixture@forge.example.invalid/team/svc.git"}}
        with self.assertRaisesRegex(RepositorySyncError, "contain no credentials") as caught:
            remote_location(entry, environ={})
        self.assertNotIn("fixture", str(caught.exception))

    def test_missing_remote_block_points_at_the_reference(self):
        with self.assertRaisesRegex(RepositorySyncError, "has no remote.url"):
            remote_location({"id": "api"}, environ={})

    def test_empty_url_is_rejected(self):
        with self.assertRaisesRegex(RepositorySyncError, "empty remote.url"):
            remote_location({"id": "api", "remote": {"url": " "}}, environ={})

    def test_token_env_without_a_header_is_rejected(self):
        entry = {"id": "api", "remote": {"url": "https://x/y.git", "auth": {"token_env": "T"}}}
        with self.assertRaisesRegex(RepositorySyncError, "auth.token_env without auth.header"):
            remote_location(entry, environ={"T": "x"})

    def test_unset_token_env_is_reported(self):
        entry = {
            "id": "api",
            "remote": {
                "url": "https://x/y.git",
                "auth": {"token_env": "T", "header": "PRIVATE-TOKEN: {token}"},
            },
        }
        with self.assertRaisesRegex(RepositorySyncError, "T is not set"):
            remote_location(entry, environ={})

    def test_sync_errors_are_operator_errors(self):
        self.assertTrue(issubclass(RepositorySyncError, AgentNextError))


    def test_a_plain_http_forge_may_take_a_token_when_it_is_declared(self):
        profile = {"forge": {"env_group": "GITLAB"}}
        entry = {"id": "api", "remote": {"url": "http://forge.test/team/api.git"}}
        _url, token, header = remote_location(
            entry,
            profile=profile,
            environ={"GITLAB_BASE_URL": "http://forge.test", "GITLAB_PRIVATE_TOKEN": "t"},
        )
        self.assertEqual(token, "t")
        self.assertIn("Authorization: Basic", header)

    def test_a_plain_http_host_that_was_not_declared_rejects_a_token(self):
        entry = {
            "id": "api",
            "remote": {
                "url": "http://other.test/x.git",
                "auth": {"token_env": "T", "header": "PRIVATE-TOKEN: {token}"},
            },
        }
        with self.assertRaisesRegex(RepositorySyncError, "requires an HTTPS"):
            remote_location(entry, environ={"T": "x"})


class DerivationTests(unittest.TestCase):
    def setUp(self):
        self.profile = {
            "project": {"id": "demo"},
        }

    def test_the_env_group_derives_the_url_without_a_per_repository_remote(self):
        url, token, header = remote_location(
            {"id": "api"},
            profile=self.profile,
            environ={
                "GITLAB_BASE_URL": "https://forge.test/",
                "GITLAB_PROJECT_NAMESPACE": "team/apps",
                "GITLAB_PRIVATE_TOKEN": "t",
            },
        )
        self.assertEqual(url, "https://forge.test/team/apps/api.git")
        self.assertEqual(token, "t")
        self.assertEqual(header, "Authorization: Basic " + base64.b64encode(b"oauth2:t").decode())

    def test_a_repository_url_overrides_the_forge(self):
        url, token, header = remote_location(
            {"id": "api", "remote": {"url": "https://github.com/acme/api.git"}},
            profile=self.profile,
            environ={"GITLAB_BASE_URL": "https://forge.test", "GITLAB_PRIVATE_TOKEN": "t"},
        )
        self.assertEqual(url, "https://github.com/acme/api.git")
        self.assertEqual((token, header), (None, None))

    def test_no_forge_and_no_url_names_the_environment_variable(self):
        with self.assertRaisesRegex(RepositorySyncError, "no GITLAB_BASE_URL"):
            remote_location({"id": "api"}, profile={"project": {"id": "demo"}}, environ={})

    def test_env_supplies_the_forge_when_the_profile_does_not(self):
        url, token, header = remote_location(
            {"id": "api"},
            profile={"project": {"id": "demo"}},
            environ={
                "GITLAB_BASE_URL": "https://forge.test/",
                "GITLAB_PROJECT_NAMESPACE": "team/apps",
                "GITLAB_PRIVATE_TOKEN": "t",
                "GITLAB_USERNAME": "employee",
            },
        )
        self.assertEqual(url, "https://forge.test/team/apps/api.git")
        self.assertEqual(token, "t")
        self.assertEqual(header, "Authorization: Basic " + base64.b64encode(b"employee:t").decode())

    def test_explicit_same_origin_uses_scoped_git_authentication(self):
        requested = "https://forge.test/team/api.git"
        url, token, header = remote_location(
            {"id": "api", "remote": {"url": requested}},
            environ={"GITLAB_BASE_URL": "https://forge.test:443", "GITLAB_PRIVATE_TOKEN": "t"},
        )
        env = _git_env(url, token, header)
        matched = subprocess.run(
            ["git", "config", "--get-urlmatch", "http.extraHeader", url],
            env=env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(matched.stdout.strip(), header)
        self.assertEqual(env["GIT_CONFIG_KEY_1"], f"http.{url}.followRedirects")
        self.assertEqual(env["GIT_CONFIG_VALUE_1"], "false")

    def test_plaintext_host_outside_the_declared_forge_gets_no_token(self):
        _url, token, header = remote_location(
            {"id": "api", "remote": {"url": "http://other.test/x.git"}},
            environ={"GITLAB_BASE_URL": "http://forge.test", "GITLAB_PRIVATE_TOKEN": "t"},
        )
        self.assertIsNone(token)
        self.assertIsNone(header)

    def test_profile_can_name_another_forge_group(self):
        profile = {
            "project": {"id": "demo"},
            "forge": {"env_group": "GITHUB"},
            "repositories": {"product": [{"id": "shop", "path": "outputs/demo/repositories/product/shop"}]},
        }
        environ = {
            "GITHUB_BASE_URL": "https://github.com",
            "GITHUB_OWNER": "acme",
            "GITHUB_TOKEN": "secret",
        }
        entry = {"id": "shop"}
        url, token, header = remote_location(entry, profile=profile, environ=environ)
        self.assertEqual(url, "https://github.com/acme/shop.git")
        self.assertEqual((token, header), ("secret", "Authorization: Bearer {token}"))

    def test_forge_derivation_participates_in_sync_status(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            results = sync_repositories(
                root,
                {
                    "project": {"id": "demo"},
                    "forge": {"env_group": "GITLAB"},
                    "repositories": {"product": [{"id": "api", "path": "x/api"}]},
                },
                dry_run=True,
                environ={
                    "GITLAB_BASE_URL": "http://127.0.0.1:1",
                    "GITLAB_PROJECT_NAMESPACE": "t",
                },
            )
            self.assertEqual(results[0][0], "api")
            self.assertTrue(results[0][1].startswith("would clone "))


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        origin = self.root / "origin"
        origin.mkdir()
        run(["git", "init", "--quiet", "-b", "main"], origin)
        run(["git", "config", "user.email", "a@b.c"], origin)
        run(["git", "config", "user.name", "a"], origin)
        (origin / "README.md").write_text("hello\n", encoding="utf-8")
        run(["git", "add", "README.md"], origin)
        run(["git", "commit", "--quiet", "-m", "init"], origin)
        self.bare = self.root / "origin.git"
        run(["git", "clone", "--quiet", "--bare", str(origin), str(self.bare)], self.root)
        self.profile = {
            "project": {"id": "demo"},
            "repositories": {
                "product": [
                    {
                        "id": "api",
                        "path": "outputs/demo/repositories/product/api",
                        "default_branch": "main",
                        "remote": {"url": str(self.bare)},
                    }
                ]
            },
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_clones_a_missing_repository_and_reports_present_afterwards(self):
        results = sync_repositories(self.root, self.profile)
        self.assertEqual(results, [("api", "cloned")])
        checkout = self.root / "outputs/demo/repositories/product/api"
        self.assertTrue((checkout / ".git").is_dir())
        self.assertEqual((checkout / "README.md").read_text(encoding="utf-8"), "hello\n")
        self.assertEqual(sync_repositories(self.root, self.profile), [("api", "present")])

    def test_dry_run_resolves_the_remote_without_touching_the_disk(self):
        results = sync_repositories(self.root, self.profile, dry_run=True)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0][0], "api")
        self.assertTrue(results[0][1].startswith("would clone "))
        self.assertFalse((self.root / "outputs").exists())

    def test_unknown_only_id_is_rejected(self):
        with self.assertRaisesRegex(RepositorySyncError, "unknown repository id"):
            sync_repositories(self.root, self.profile, only=["nope"])

    def test_repository_without_remote_is_reported_not_cloned(self):
        profile = {
            "project": {"id": "demo"},
            "repositories": {"product": [{"id": "local", "path": "x"}]},
        }
        self.assertEqual(
            sync_repositories(self.root, profile, environ={}), [("local", "no remote url")]
        )

    def test_repository_entries_keep_the_group(self):
        entries = repository_entries(self.profile)
        self.assertEqual(entries[0]["group"], "product")

    def test_cli_fetches_only_run_selections_and_records_actual_commits(self):
        from tools.cli import main

        def invoke(*args, expected=0):
            output = io.StringIO()
            with redirect_stdout(output):
                result = main([*args, "--root", str(self.root)])
            self.assertEqual(result, expected, output.getvalue())
            return output.getvalue()

        invoke("init", "--project-id", "demo", "--name", "Demo")
        project = ("--project", "demo")
        invoke("run", *project, "--run-id", "feature", "--workflow", "feature-quality", "--capability", "feature-intake")
        workspace = self.root / "outputs/demo"
        state_path = workspace / "runs/feature/state.json"
        before = state_path.read_bytes()
        command = (
            "repositories", *project, "--run-id", "feature",
            "--repo", f"id=api,url={self.bare.as_uri()},branch=main",
            "--repo", f"id=web,url={self.bare.as_uri()}",
        )
        self.assertIn("would clone", invoke(*command, "--dry-run"))
        self.assertEqual(state_path.read_bytes(), before)
        self.assertFalse((workspace / "repositories/product/feature").exists())
        commit = subprocess.check_output(["git", "--git-dir", str(self.bare), "rev-parse", "HEAD"], text=True).strip()
        self.assertIn(f"OK api cloned path=outputs/demo/repositories/product/feature/api commit={commit}", invoke(*command))
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual({(item["name"], item["commit"]) for item in state["repositories"]["dev"]}, {("api", commit), ("web", commit)})
        self.assertEqual({item["repo"] for item in state["repository_evidence"]}, {"api", "web"})
        self.assertTrue((workspace / "repositories/product/feature/api/.git").is_dir())
        self.assertIn("OK api present", invoke(*command))


if __name__ == "__main__":
    unittest.main()


class CommandTests(unittest.TestCase):
    def test_cli_reports_each_repository_status(self):
        import io
        from contextlib import redirect_stdout

        from tools.cli import main

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            origin = root / "origin"
            origin.mkdir()
            run(["git", "init", "--quiet", "-b", "main"], origin)
            run(["git", "config", "user.email", "a@b.c"], origin)
            run(["git", "config", "user.name", "a"], origin)
            (origin / "a.txt").write_text("x\n", encoding="utf-8")
            run(["git", "add", "a.txt"], origin)
            run(["git", "commit", "--quiet", "-m", "init"], origin)
            bare = root / "origin.git"
            run(["git", "clone", "--quiet", "--bare", str(origin), str(bare)], root)
            profile = root / "config" / "demo.yaml"
            profile.parent.mkdir()
            profile.write_text(
                "schema_version: 1\n"
                "project:\n  id: demo\n  name: Demo\n"
                "knowledge:\n  root: outputs/demo/knowledge\n  template: standard-product\n"
                "  index: outputs/demo/knowledge/_index.md\n"
                "repositories:\n  product:\n"
                "    - id: api\n      path: outputs/demo/repositories/product/api\n"
                f"      default_branch: main\n      remote:\n        url: {bare}\n",
                encoding="utf-8",
            )
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main(["repositories", "--project", str(profile), "--root", str(root)])
            self.assertEqual(code, 0, buffer.getvalue())
            self.assertIn("OK api cloned", buffer.getvalue())
            self.assertTrue((root / "outputs/demo/repositories/product/api/.git").is_dir())
