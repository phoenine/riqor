from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools.bootstrap import (
    InitError,
    KNOWLEDGE_SKELETON_FILES,
    KNOWLEDGE_STARTER_DOMAIN,
    init_project,
)
from tools.cli import main
from tools.contracts import REPOSITORY_ROOT
from helpers import seed_automation_repository
from tools.knowledge import (
    check_backlinks,
    generate_backlinks,
    validate_knowledge_pages,
)
from tools.contracts import (
    load_markdown_frontmatter,
    load_yaml,
    validate_project_profile,
    validate_schema,
)
from tools.knowledge import validate_knowledge_page, validate_knowledge_pages


class InitProjectTests(unittest.TestCase):
    def test_empty_project_creates_valid_profile_and_knowledge(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="sample-project",
                name="Sample Project",
                tracks=["default"],
                default_track="default",
            )

            profile = load_yaml(root / result.profile_path)
            self.assertEqual(validate_project_profile(profile), [])
            self.assertEqual(
                profile["artifacts"]["root"], "outputs/sample-project"
            )
            index_path = root / result.knowledge_root / "_index.md"
            frontmatter = load_markdown_frontmatter(index_path)
            self.assertEqual(validate_schema(frontmatter, "knowledge-page"), [])
            sources = load_yaml(root / result.knowledge_root / "_sources.yaml")
            self.assertEqual(validate_schema(sources, "knowledge-sources"), [])
            self.assertEqual(sources["sources"], [])
            self.assertTrue(
                (
                    root
                    / result.knowledge_root
                    / "domains"
                    / KNOWLEDGE_STARTER_DOMAIN
                    / "_index.md"
                ).is_file()
            )

    def test_every_knowledge_skeleton_file_comes_from_a_template(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "README.md").write_text("# source\n", encoding="utf-8")
            result = init_project(
                root=root,
                project_id="sample-project",
                name="Sample Project",
                tracks=["default"],
                default_track="default",
                sources=[Path("README.md")],
            )
            knowledge = root / result.knowledge_root
            template_dir = REPOSITORY_ROOT / "templates" / "knowledge" / "standard-product"
            expected = {
                "index.md.tmpl": knowledge / "_index.md",
                "gaps.md.tmpl": knowledge / "_gaps.md",
                "readme.md.tmpl": knowledge / "README.md",
                "page-template.md.tmpl": knowledge / "_page-template.md",
                "sources.yaml.tmpl": knowledge / "_sources.yaml",
                "domain-index.md.tmpl": (
                    knowledge / "domains" / KNOWLEDGE_STARTER_DOMAIN / "_index.md"
                ),
            }
            for template_name, rendered in expected.items():
                self.assertTrue((template_dir / template_name).is_file(), template_name)
                self.assertTrue(rendered.is_file(), rendered)
            header = (template_dir / "sources.yaml.tmpl").read_text(encoding="utf-8")
            header = header.split("schema_version:", 1)[0]
            self.assertTrue(
                (knowledge / "_sources.yaml").read_text(encoding="utf-8").startswith(header)
            )

    def test_knowledge_skeleton_has_l1_router_and_domain_index(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="sample-project",
                name="Sample Project",
                tracks=["default"],
                default_track="default",
            )

            knowledge = root / result.knowledge_root
            for filename, _template in KNOWLEDGE_SKELETON_FILES:
                self.assertTrue((knowledge / filename).is_file(), filename)
            for name in ("README.md", "_gaps.md", "_page-template.md", "_sources.yaml"):
                self.assertIn(name, {path.name for path in knowledge.iterdir()})

            index_text = (knowledge / "_index.md").read_text(encoding="utf-8")
            self.assertIn("## 按问题类型选最小知识集", index_text)
            self.assertIn("| 问题类型 | 最小页面集 | 何时需要更全 |", index_text)
            self.assertIn("## sources 段说明", index_text)
            self.assertIn(
                f"domains/{KNOWLEDGE_STARTER_DOMAIN}/_index.md", index_text
            )

            domain_index = knowledge / "domains" / KNOWLEDGE_STARTER_DOMAIN / "_index.md"
            domain_frontmatter = load_markdown_frontmatter(domain_index)
            self.assertEqual(validate_schema(domain_frontmatter, "knowledge-page"), [])
            self.assertEqual(domain_frontmatter["type"], "index")
            self.assertEqual(
                domain_frontmatter["domains"], [KNOWLEDGE_STARTER_DOMAIN]
            )
            self.assertEqual(
                domain_frontmatter["related"],
                [{"path": KNOWLEDGE_STARTER_DOMAIN, "relation": "belongs_to"}],
            )

            profile = load_yaml(root / result.profile_path)
            self.assertEqual(profile["knowledge"]["root"], result.knowledge_root.as_posix())
            self.assertEqual(
                profile["knowledge"]["index"],
                f"{result.knowledge_root.as_posix()}/_index.md",
            )

    def test_skeleton_files_are_not_validated_as_knowledge_pages(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="sample-project",
                name="Sample Project",
                tracks=["default"],
                default_track="default",
            )

            report = validate_knowledge_pages(
                root=root, knowledge_root=result.knowledge_root
            )
            self.assertEqual(report.validated, 0)
            self.assertEqual(report.issues, ())
            self.assertGreaterEqual(report.skipped, 5)

    def test_page_template_copies_into_a_valid_scenario_page(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="demo",
                name="Demo Shop",
                tracks=["default"],
                default_track="default",
            )

            knowledge = root / result.knowledge_root
            page_text = (knowledge / "_page-template.md").read_text(encoding="utf-8")
            for placeholder, value in (
                ("<domain>/<slug>", "demo/example"),
                ("domains: [<domain>]", "domains: [demo]"),
                ("- path: <domain>", "- path: demo"),
                ("<仓库路径或 wiki URL>", "docs/example-prd.md"),
                ("<commit sha / 版本号 / 文件哈希>", "a" * 40),
                ("<一句话说清这一次业务行为>", "下单时校验库存并锁定商品"),
                ("<页面标题：一次业务行为>", "下单时校验库存并锁定商品"),
                ("<owner>", "shop-team"),
            ):
                page_text = page_text.replace(placeholder, value)
            frontmatter_text = page_text.split("---", 2)[1]
            self.assertNotIn("<domain>", frontmatter_text)
            self.assertNotIn("<slug>", frontmatter_text)

            page = knowledge / "domains" / "demo" / "example.md"
            page.parent.mkdir(parents=True)
            page.write_text(page_text, encoding="utf-8")
            frontmatter = load_markdown_frontmatter(page)
            self.assertEqual(validate_schema(frontmatter, "knowledge-page"), [])
            self.assertEqual(frontmatter["id"], "demo/example")
            self.assertEqual(frontmatter["type"], "scenario")
            self.assertEqual(frontmatter["domains"], ["demo"])
            self.assertEqual(frontmatter["sources"][0]["revision"], "a" * 40)
            self.assertIsInstance(frontmatter["last_verified"], str)
            self.assertEqual(
                validate_knowledge_page(
                    frontmatter,
                    page="domains/demo/example.md",
                    root=root,
                    knowledge_root=result.knowledge_root,
                ),
                [],
            )
            for section in ("## 结论", "## 依据", "## 边界", "## 维护人"):
                self.assertIn(section, page_text)

    def test_first_body_page_keeps_the_library_valid(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="demo",
                name="Demo",
                tracks=["shared"],
                default_track="shared",
                sources=[],
            )
            knowledge = root / result.knowledge_root
            domain = knowledge / "domains" / KNOWLEDGE_STARTER_DOMAIN

            page_text = (knowledge / "_page-template.md").read_text(encoding="utf-8")
            for placeholder, value in (
                ("<domain>", KNOWLEDGE_STARTER_DOMAIN),
                ("<slug>", "example"),
                ("<一句话说清这一次业务行为>", "加入购物车后生成购物车行"),
                ("<仓库路径或 wiki URL>", "docs/checkout-prd.md"),
                ("<commit sha / 版本号 / 文件哈希>", "a" * 40),
                ("<页面标题：一次业务行为>", "加入购物车"),
                ("<owner>", "shop-team"),
                ("<...>", "场景"),
                ("<domain>/<slug>", f"{KNOWLEDGE_STARTER_DOMAIN}/example"),
            ):
                page_text = page_text.replace(placeholder, value)
            page = domain / "example.md"
            page.write_text(page_text, encoding="utf-8")

            index = domain / "_index.md"
            index_text = index.read_text(encoding="utf-8").replace(
                "| 待补充：一次可独立验收的业务行为 | — | — | — |",
                "| 加入购物车 | [example.md](example.md) | confirmed | 2026-12-01 |",
            )
            index.write_text(index_text, encoding="utf-8")

            generate_backlinks(root=root, knowledge_root=result.knowledge_root)
            report = validate_knowledge_pages(
                root=root, knowledge_root=result.knowledge_root
            )
            self.assertEqual(
                [issue.render() for issue in report.issues],
                [],
            )
            backlinks = check_backlinks(
                root=root, knowledge_root=result.knowledge_root
            )
            self.assertTrue(backlinks.ok, backlinks.detail)

    def test_sources_are_registered_without_becoming_confirmed_knowledge(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "docs" / "prd.md"
            source.parent.mkdir()
            source.write_text("# PRD\n", encoding="utf-8")

            result = init_project(
                root=root,
                project_id="sample-project",
                name="Sample Project",
                tracks=["web", "backend"],
                default_track="backend",
                sources=[Path("docs/prd.md")],
            )

            sources = load_yaml(root / result.knowledge_root / "_sources.yaml")
            self.assertEqual(
                sources["sources"],
                [
                    {
                        "type": "document",
                        "reference": "docs/prd.md",
                        "status": "registered",
                    }
                ],
            )
            gaps = (root / result.knowledge_root / "_gaps.md").read_text(encoding="utf-8")
            self.assertIn("have not been synthesized into confirmed knowledge", gaps)

    def test_project_without_tracks_omits_the_keys_and_policies(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(root=root, project_id="plain", name="Plain")
            profile = load_yaml(root / result.profile_path)
            self.assertNotIn("tracks", profile["project"])
            self.assertNotIn("default_track", profile["project"])
            self.assertNotIn("policies", profile)
            self.assertEqual(validate_project_profile(profile), [])
            self.assertEqual(main(["doctor", "--root", str(root), "--project", "plain"]), 0)

    def test_existing_project_is_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = init_project(
                root=root,
                project_id="sample-project",
                name="Sample Project",
                tracks=["default"],
                default_track="default",
            )
            original = (root / first.profile_path).read_text(encoding="utf-8")

            with self.assertRaisesRegex(InitError, "already exists"):
                init_project(
                    root=root,
                    project_id="sample-project",
                    name="Replacement",
                    tracks=["default"],
                    default_track="default",
                )
            self.assertEqual((root / first.profile_path).read_text(encoding="utf-8"), original)

    def test_source_outside_root_is_rejected_before_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, tempfile.NamedTemporaryFile() as source:
            root = Path(temporary)
            with self.assertRaisesRegex(InitError, "under the repository root"):
                init_project(
                    root=root,
                    project_id="sample-project",
                    name="Sample Project",
                    tracks=["default"],
                    default_track="default",
                    sources=[Path(source.name)],
                )
            self.assertFalse((root / "config/sample-project.yaml").exists())
            self.assertFalse((root / "knowledge/sample-project").exists())

    def test_default_track_must_be_declared(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(InitError, "default track"):
                init_project(
                    root=Path(temporary),
                    project_id="sample-project",
                    name="Sample Project",
                    tracks=["web"],
                    default_track="backend",
                )

    def test_api_automation_preset_adds_pinned_profile_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="iot-ops",
                name="IoT Ops",
                tracks=["default"],
                default_track="default",
            )
            seed_automation_repository(root, "iot-ops")

            profile = load_yaml(root / result.profile_path)
            self.assertEqual(
                profile["repositories"]["automation"],
                [
                    {
                        "id": "iot-ops-api-test",
                        "path": "outputs/iot-ops/repositories/automation/iot-ops-api-test",
                        "capabilities": ["api"],
                    }
                ],
            )
            integration = profile["integrations"]["api_automation"]
            self.assertEqual(integration["skill"], "pytest-yaml-api")
            self.assertRegex(integration["config"]["runtime_revision"], r"^[0-9a-f]{40}$")
            self.assertFalse((root / "outputs/iot-ops/repositories/automation/iot-ops-api-test").exists())

    def test_workspace_holds_knowledge_runs_and_repositories(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="sample-project",
                name="Sample Project",
                tracks=["default"],
                default_track="default",
            )
            seed_automation_repository(root, "sample-project")

            workspace = root / "outputs/sample-project"
            for relative in (
                "knowledge/_index.md",
                "runs",
                "repositories/automation",
                "repositories/product",
                "repositories/tools",
            ):
                self.assertTrue((workspace / relative).exists(), relative)
            self.assertFalse((root / "knowledge").exists())
            self.assertFalse((root / "runs").exists())
            self.assertFalse((root / "repositories").exists())
            profile = load_yaml(root / result.profile_path)
            self.assertEqual(profile["knowledge"]["root"], "outputs/sample-project/knowledge")
            self.assertEqual(
                profile["repositories"]["automation"][0]["path"],
                "outputs/sample-project/repositories/automation/sample-project-api-test",
            )

    def test_creates_project_scoped_env_template(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = init_project(
                root=root,
                project_id="sample-project",
                name="Sample Project",
                tracks=["default"],
                default_track="default",
            )

            template = root / result.env_template_path
            self.assertEqual(
                result.env_template_path.as_posix(),
                "outputs/sample-project/.env.example",
            )
            body = template.read_text(encoding="utf-8")
            for name in (
                "TEST_SERVER_NAME",
                "TEST_SERVER_SSH_HOST",
                "PG_PASSWORD",
                "REDIS_HOST",
            ):
                self.assertIn(f"{name}=\n", body)
            # Tool credentials stay in the shared root file.
            self.assertNotIn("ZENTAO_BASE_URL", body)
            self.assertNotIn("GITLAB_PRIVATE_TOKEN", body)
            self.assertIn("repository root `.env`", body)


class InitCliTests(unittest.TestCase):
    def test_trackless_project_passes_release_baseline_gate(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = ("--project", "plain")
            commands = (
                ("init", "--project-id", "plain", "--name", "Plain"),
                ("run", *project, "--workflow", "release-acceptance", "--capability", "release-baseline", "--run-id", "release"),
                ("record", "--run-id", "release", "--target", "fixture", "--note", "knowledge_not_applicable:fixture", "--note", "repository_not_applicable:fixture", "--note", "release_baseline:fixture"),
                ("gate", *project, "--run-id", "release"),
            )
            for command in commands:
                output = io.StringIO()
                with redirect_stdout(output):
                    code = main([*command, "--root", str(root)])
                self.assertEqual(code, 0, output.getvalue())

    def test_cli_creates_a_project_without_tracks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = io.StringIO()
            with redirect_stdout(output):
                status = main(
                    [
                        "init",
                        "--root",
                        temporary,
                        "--project-id",
                        "sample-project",
                        "--name",
                        "Sample Project",
                    ]
                )
            self.assertEqual(status, 0)
            self.assertIn("OK registered sources 0", output.getvalue())
            profile = load_yaml(Path(temporary) / "config/sample-project.yaml")
            self.assertNotIn("tracks", profile["project"])
            self.assertNotIn("policies", profile)

    def test_cli_resolves_a_project_profile_by_id(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(
                    main(
                        [
                            "init",
                            "--root",
                            temporary,
                            "--project-id",
                            "sample-project",
                            "--name",
                            "Sample Project",
                        ]
                    ),
                    0,
                )

            output = io.StringIO()
            with redirect_stdout(output):
                status = main(
                    [
                        "doctor",
                        "--root",
                        temporary,
                        "--project",
                        "sample-project",
                    ]
                )
            self.assertEqual(status, 0, output.getvalue())
            self.assertIn("project sample-project", output.getvalue())

            missing = io.StringIO()
            with redirect_stdout(missing):
                status = main(
                    ["doctor", "--root", temporary, "--project", "no-such-profile"]
                )
            self.assertEqual(status, 1)
            self.assertIn("unknown project profile: no-such-profile", missing.getvalue())
            self.assertIn("sample-project", missing.getvalue().split("available:", 1)[1])


if __name__ == "__main__":
    unittest.main()
