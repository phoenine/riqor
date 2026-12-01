from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from tools.cli import main
from tools.skill_drift import (
    SkillDriftError,
    compare,
    distributed_skills,
    extra_profile_skills,
    resolve_profile_skills,
    summarise,
)


def write_skill(root: Path, name: str, files: dict[str, str]) -> None:
    for relative, text in files.items():
        target = root / "skills" / name / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


def snapshot(root: Path) -> dict[str, tuple[int, bytes]]:
    return {
        str(path): (path.stat().st_mtime_ns, path.read_bytes())
        for path in sorted(Path(root).rglob("*"))
        if path.is_file()
    }


class SkillDriftTests(unittest.TestCase):
    def test_reports_modified_missing_and_extra_files(self) -> None:
        with tempfile.TemporaryDirectory() as repo_dir, tempfile.TemporaryDirectory() as profile_dir:
            repo, profile = Path(repo_dir), Path(profile_dir)
            write_skill(repo, "alpha", {"SKILL.md": "a\nb\n", "references/keep.md": "x\n"})
            write_skill(profile, "alpha", {"SKILL.md": "a\nb\nc\n", "references/new.md": "y\n"})
            entries = compare(repo, profile / "skills")
            by_path = {entry.path: entry for entry in entries}
            self.assertEqual(set(by_path), {"SKILL.md", "references/keep.md", "references/new.md"})
            self.assertEqual(by_path["SKILL.md"].status, "modified")
            self.assertEqual((by_path["SKILL.md"].repo_lines, by_path["SKILL.md"].profile_lines), (2, 3))
            self.assertEqual(by_path["references/keep.md"].status, "only_in_repo")
            self.assertEqual(by_path["references/new.md"].status, "only_in_profile")
            summary = summarise(entries)
            self.assertEqual(
                summary,
                {
                    "total": 3,
                    "ignored": 0,
                    "drift": 3,
                    "only_in_profile": 1,
                    "only_in_repo": 1,
                    "modified": 1,
                },
            )

    def test_identical_trees_report_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as repo_dir, tempfile.TemporaryDirectory() as profile_dir:
            repo, profile = Path(repo_dir), Path(profile_dir)
            write_skill(repo, "alpha", {"SKILL.md": "same\n"})
            write_skill(profile, "alpha", {"SKILL.md": "same\n"})
            self.assertEqual(compare(repo, profile / "skills"), [])

    def test_ignore_rows_keep_their_reason(self) -> None:
        with tempfile.TemporaryDirectory() as repo_dir, tempfile.TemporaryDirectory() as profile_dir:
            repo, profile = Path(repo_dir), Path(profile_dir)
            write_skill(repo, "alpha", {"SKILL.md": "a\n"})
            write_skill(profile, "alpha", {"SKILL.md": "b\n"})
            entries = compare(repo, profile / "skills", ignore=[{"skill": "alpha", "path": "SKILL.md", "reason": "held back"}])
            self.assertTrue(entries[0].ignored)
            self.assertEqual(entries[0].reason, "held back")
            self.assertEqual(summarise(entries)["drift"], 0)
            no_reason = compare(repo, profile / "skills", ignore=[{"skill": "alpha", "path": "*", "reason": ""}])
            self.assertEqual(no_reason[0].reason, "(no reason recorded)")

    def test_distributed_skills_skip_directories_without_skill_md(self) -> None:
        with tempfile.TemporaryDirectory() as repo_dir:
            repo = Path(repo_dir)
            write_skill(repo, "alpha", {"SKILL.md": "a\n"})
            (repo / "skills" / "__pycache__").mkdir(parents=True)
            (repo / "skills" / "loose").mkdir()
            self.assertEqual(distributed_skills(repo), ["alpha"])

    def test_profile_skills_resolution_precedence(self) -> None:
        from_env = resolve_profile_skills(
            Path("/nonexistent"), environ={"AGENT_NEXT_PROFILE_SKILLS": "/tmp/env-skills"}
        )
        self.assertEqual(from_env, Path("/tmp/env-skills"))
        from_flag = resolve_profile_skills(
            Path("/nonexistent"),
            Path("/tmp/flag-skills"),
            environ={"AGENT_NEXT_PROFILE_SKILLS": "/tmp/env-skills"},
        )
        self.assertEqual(from_flag, Path("/tmp/flag-skills"))

    def test_missing_profile_directory_explains_the_two_sources(self) -> None:
        with tempfile.TemporaryDirectory() as repo_dir:
            with self.assertRaises(SkillDriftError) as caught:
                resolve_profile_skills(Path(repo_dir), environ={})
            message = str(caught.exception)
            self.assertIn("--profile-skills", message)
            self.assertIn("AGENT_NEXT_PROFILE_SKILLS", message)

    def test_compare_never_writes_to_the_profile(self) -> None:
        with tempfile.TemporaryDirectory() as repo_dir, tempfile.TemporaryDirectory() as profile_dir:
            repo, profile = Path(repo_dir), Path(profile_dir)
            write_skill(repo, "alpha", {"SKILL.md": "a\n", "references/x.md": "x\n"})
            write_skill(profile, "alpha", {"SKILL.md": "b\n", "references/y.md": "y\n"})
            before = snapshot(profile)
            with contextlib.redirect_stdout(io.StringIO()):
                exit_code = main(["skills", "--root", str(repo), "--profile-skills", str(profile / "skills")])
            self.assertEqual(exit_code, 0)
            self.assertEqual(snapshot(profile), before)

    def test_cli_reports_drift_and_honours_fail_on_drift(self) -> None:
        with tempfile.TemporaryDirectory() as repo_dir, tempfile.TemporaryDirectory() as profile_dir:
            repo, profile = Path(repo_dir), Path(profile_dir)
            write_skill(repo, "alpha", {"SKILL.md": "a\n"})
            write_skill(profile, "alpha", {"SKILL.md": "b\n"})
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(["skills", "--root", str(repo), "--profile-skills", str(profile / "skills")]), 0)
            self.assertIn("DRIFT FOUND", stdout.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    main(["skills", "--root", str(repo), "--profile-skills", str(profile / "skills"), "--fail-on-drift"]),
                    1,
                )
            write_skill(repo, "alpha", {"SKILL.md": "b\n"})
            clean = io.StringIO()
            with contextlib.redirect_stdout(clean):
                self.assertEqual(main(["skills", "--root", str(repo), "--profile-skills", str(profile / "skills")]), 0)
            self.assertIn("PASSED", clean.getvalue())

    def test_extra_skills_are_profile_only(self) -> None:
        with tempfile.TemporaryDirectory() as repo_dir, tempfile.TemporaryDirectory() as profile_dir:
            repo, profile = Path(repo_dir), Path(profile_dir)
            write_skill(repo, "alpha", {"SKILL.md": "a\n"})
            write_skill(profile, "alpha", {"SKILL.md": "a\n"})
            write_skill(profile, "beta", {"SKILL.md": "b\n"})
            self.assertEqual(extra_profile_skills(repo, profile / "skills"), ["beta"])
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                main(["skills", "--root", str(repo), "--profile-skills", str(profile / "skills"), "--extra-skills"])
            self.assertIn("profile-only skills (1, not distributed): beta", stdout.getvalue())

    def test_missing_profile_directory_is_a_configuration_error(self) -> None:
        with tempfile.TemporaryDirectory() as repo_dir:
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stderr):
                code = main(
                    ["skills", "--root", repo_dir, "--profile-skills", str(Path(repo_dir) / "absent")]
                )
            self.assertEqual(code, 2)
            self.assertIn("not found", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
