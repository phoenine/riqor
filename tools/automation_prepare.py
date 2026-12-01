from __future__ import annotations

try:  # imported as ``tools.<module>``
    from .errors import AgentNextError
except ImportError:  # imported as a flat module (scripts, tests)
    from errors import AgentNextError

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .automation_provider import (
    AutomationProviderBinding,
    AutomationProviderError,
    consumer_dependency,
    load_automation_provider,
    render_install_command,
    render_prepare_arguments,
)
from .inventory import ArtifactRecord, load_inventory
from .parse_markdown_cases import CASE_HEADING_RE
from .artifact_frontmatter import CLASSIFICATION_COLUMNS
from .validate_artifact import validate_artifact_file


class AutomationPrepareError(AgentNextError):
    """Raised when automation preparation cannot proceed safely."""


@dataclass(frozen=True)
class AutomationPrepareResult:
    status: str
    destination: Path | None
    eligible_cases: tuple[str, ...]
    generated_files: tuple[Path, ...] = ()


@dataclass(frozen=True)
class AutomationSelection:
    classification: ArtifactRecord
    test_cases: ArtifactRecord
    run_inputs: tuple[ArtifactRecord, ...]
    eligible_cases: tuple[str, ...]
    repository: dict[str, Any] | None
    provider: AutomationProviderBinding | None
    automation_target: str = "api"


def _classification_rows(text: str) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not cells or not cells[0].startswith("TC-"):
            continue
        if len(cells) != len(CLASSIFICATION_COLUMNS):
            raise AutomationPrepareError(
                f"classification row {cells[0]} has {len(cells)} cells; "
                f"expected {len(CLASSIFICATION_COLUMNS)}"
            )
        rows.append((cells[0], cells[1], cells[2], cells[8]))
    return rows


def render_automation_implementation(
    *,
    project_id: str,
    repository_id: str,
    runtime_dependency: str,
    result: AutomationPrepareResult,
    classification_reference: str,
    test_cases_reference: str,
    installed: bool,
    automation_target: str = "api",
) -> str:
    file_rows = "\n".join(
        f"| {path.as_posix()} | generated consumer file | create or verify |"
        for path in result.generated_files
    )
    coverage_rows = "\n".join(
        f"| none | {case_id} | none | none | "
        f"{classification_reference} / {test_cases_reference} | not_applicable | "
        "framework prepared; case generation pending |"
        for case_id in result.eligible_cases
    )
    trace_rows = "\n".join(
        f"| {case_id} | none | automation_pending |"
        for case_id in result.eligible_cases
    )
    install_status = "passed" if installed else "not_run"
    install_evidence = "pinned dependency resolved" if installed else "--no-install selected"
    return f"""# 自动化实现记录

## 摘要

- 项目：{project_id}
- 自动化仓库：{repository_id}
- 自动化类型：{automation_target}
- 框架依赖：{runtime_dependency}
- 实现模式：bootstrap
- 目标环境：not_executed

## 来源覆盖

| AUTO ID | TC | DATA | TP | REQ / BR / RISK / Q | Assertion Type | 说明 |
|---|---|---|---|---|---|---|
{coverage_rows}

## 生成文件

| 文件 | 用途 | 变更类型 |
|---|---|---|
{file_rows}

## 静态校验

| 命令 | 结果 | 证据 |
|---|---|---|
| provider scaffold | passed | consumer project {result.status} |
| provider install | {install_status} | {install_evidence} |

## 执行边界

- 是否执行：no
- 确认记录：not_required_for_local_scaffold
- 副作用与清理：未执行测试，未修改共享环境或远端仓库

## 覆盖缺口

| Gap | 原因 | 后续动作 |
|---|---|---|
| {automation_target} case generation | 当前步骤只准备框架 | 根据已验证契约生成可执行 AUTO testcase |

## 可追溯关系

| From | To | Relation |
|---|---|---|
{trace_rows}
"""


def select_automation_inputs(
    *,
    root: Path,
    profile: dict[str, Any],
    classification_artifact_id: str,
    test_cases_artifact_id: str,
    repository_id: str | None = None,
    automation_target: str = "api",
) -> AutomationSelection:
    if automation_target not in {"api", "web"}:
        raise AutomationPrepareError("automation target must be api or web")
    inventory = load_inventory(root, profile)
    if inventory.errors:
        raise AutomationPrepareError("invalid inventory: " + "; ".join(inventory.errors))
    records = {record.artifact_id: record for record in inventory.records}
    classification = records.get(classification_artifact_id)
    test_cases = records.get(test_cases_artifact_id)
    for label, record, expected_type in (
        ("classification", classification, "automation_classification"),
        ("test cases", test_cases, "test_cases"),
    ):
        if record is None:
            raise AutomationPrepareError(f"{label} artifact does not exist")
        if record.artifact_type != expected_type:
            raise AutomationPrepareError(
                f"{label} artifact must have type {expected_type}, got {record.artifact_type}"
            )
        if record.effective_status != "ready":
            raise AutomationPrepareError(
                f"{label} artifact must be ready, got {record.effective_status}"
            )
    assert classification is not None and test_cases is not None
    if classification.scope_id != test_cases.scope_id:
        raise AutomationPrepareError("classification and test cases must belong to the same scope")
    selected_suite = f"{test_cases.artifact_id}@{test_cases.revision}"
    suite_references = {
        source for source in classification.metadata["source_artifacts"]
        if records[source.rpartition("@")[0]].artifact_type == "test_cases"
    }
    if suite_references and suite_references != {selected_suite}:
        raise AutomationPrepareError(
            f"classification refers to {', '.join(sorted(suite_references))}; "
            f"selected test cases are {selected_suite}"
        )
    classification_path = root / classification.metadata["content_path"]
    validation_errors = validate_artifact_file(
        classification_path,
        expected_artifact_type="automation_classification",
    )
    if validation_errors:
        raise AutomationPrepareError(
            "classification artifact validation failed: " + "; ".join(validation_errors)
        )
    rows = _classification_rows(classification_path.read_text(encoding="utf-8"))
    eligible_targets = {automation_target, "hybrid"}
    eligible = [
        row
        for row in rows
        if row[1] in {"A0", "A1"} and row[2] in eligible_targets
    ]
    if eligible and not suite_references:
        raise AutomationPrepareError(
            "classification has no source test case suite; register it with its source id@revision"
        )
    case_path = root / test_cases.metadata["content_path"]
    case_ids = {
        match.group(1) for match in CASE_HEADING_RE.finditer(case_path.read_text(encoding="utf-8"))
    }
    missing_cases = sorted({row[0] for row in eligible} - case_ids)
    if missing_cases:
        raise AutomationPrepareError(
            f"classified cases are missing from {selected_suite}: {', '.join(missing_cases)}"
        )
    records_by_reference = {
        f"{record.artifact_id}@{record.revision}": record
        for record in inventory.records
    }
    run_inputs: list[ArtifactRecord] = []
    visited: set[str] = set()

    def add_input(record: ArtifactRecord) -> None:
        reference = f"{record.artifact_id}@{record.revision}"
        if reference in visited:
            return
        visited.add(reference)
        for source_reference in record.metadata["source_artifacts"]:
            source = records_by_reference.get(source_reference)
            if source is None or source.effective_status != "ready":
                raise AutomationPrepareError(
                    f"source artifact is not ready or revision changed: {source_reference}"
                )
            add_input(source)
        run_inputs.append(record)

    add_input(test_cases)
    add_input(classification)
    if not eligible:
        return AutomationSelection(
            classification,
            test_cases,
            tuple(run_inputs),
            (),
            None,
            None,
            automation_target,
        )
    try:
        provider = load_automation_provider(
            root=root,
            profile=profile,
            capability=automation_target,
            repository_id=repository_id,
        )
    except AutomationProviderError as exc:
        raise AutomationPrepareError(str(exc)) from exc
    repository = provider.repository
    mismatches = sorted({row[3] for row in eligible if row[3] != repository["id"]})
    if mismatches:
        raise AutomationPrepareError(
            f"eligible classification destination must be {repository['id']}, got: "
            + ", ".join(mismatches)
        )
    return AutomationSelection(
        classification,
        test_cases,
        tuple(run_inputs),
        tuple(row[0] for row in eligible),
        repository,
        provider,
        automation_target,
    )


def prepare_automation(
    *,
    root: Path,
    selection: AutomationSelection,
    install: bool = True,
) -> AutomationPrepareResult:
    root = root.resolve()
    if not selection.eligible_cases:
        return AutomationPrepareResult("skipped", None, ())

    assert selection.repository is not None
    assert selection.provider is not None
    repository = selection.repository
    binding = selection.provider
    provider = binding.provider

    destination = (root / str(repository["path"])).resolve()
    try:
        destination.relative_to(root)
    except ValueError as exc:
        raise AutomationPrepareError("automation repository path escapes workspace root") from exc

    dependency = consumer_dependency(binding)
    manifest = destination / provider["consumer"]["manifest"]
    prepared = destination.is_dir() and manifest.is_file()
    if prepared:
        if dependency not in manifest.read_text(encoding="utf-8"):
            raise AutomationPrepareError(
                f"existing automation project lacks configured dependency: {manifest}"
            )
        status = "reused"
    else:
        prepare = provider["prepare"]
        script_value = prepare["script"]
        skill_root = binding.provider_path.parent.resolve()
        script = (skill_root / script_value).resolve()
        command = [
            sys.executable,
            str(script),
            *render_prepare_arguments(binding, destination),
        ]
        try:
            subprocess.run(command, check=True)
        except subprocess.CalledProcessError as exc:
            raise AutomationPrepareError(f"automation provider failed with exit code {exc.returncode}") from exc
        status = "created"

    if install:
        try:
            subprocess.run(
                render_install_command(binding, destination), check=True
            )
        except subprocess.CalledProcessError as exc:
            raise AutomationPrepareError(f"automation dependency install failed with exit code {exc.returncode}") from exc
    generated_files = tuple(
        path.relative_to(root)
        for path in sorted(destination.rglob("*"))
        if path.is_file() and ".venv" not in path.parts
    )
    return AutomationPrepareResult(
        status,
        destination,
        selection.eligible_cases,
        generated_files,
    )
