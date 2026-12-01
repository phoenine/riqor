#!/usr/bin/env python3
"""跨产物追溯审计：用例集复核时先跑这个，再做人工语义判断。

用法:
    python audit_case_traceability.py <含 requirement-spec / risk-analysis /
                                      test-points / test-cases 的目录>

补充审计:
  - 引用悬空: test-points / test-cases 引用了未定义的 TP / REQ / BR / RISK
  - 覆盖遗漏: 已定义的 TP 既没有被任何 TC 引用，也没有在缺口段登记
  - 计数漂移: 摘要里声明的用例条数与实际 TC 块数
  - DATA-### 跨用例唯一性

退出码 1 表示有待处理项，0 表示结构一致（语义缺口仍需人工看）。
"""
from __future__ import annotations

import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))
from tools.traceability_lint import HEADING_DEFINITION_PATTERNS, extract_definitions  # noqa: E402

GAP_SECTION_RE = re.compile(
    r"^##[ \t]+(?:覆盖缺口|Coverage Gap)[ \t]*$\n(.*?)(?=^#{1,2}[ \t]+|\Z)",
    re.MULTILINE | re.DOTALL,
)


def read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def ids(text: str, prefix: str) -> set[str]:
    pattern = rf"(?<![A-Z0-9_-]){prefix}-\d+(?![A-Z0-9_-])"
    return set(re.findall(pattern, text))


def main(argv: list[str]) -> int:
    root = pathlib.Path(argv[1] if len(argv) > 1 else ".")
    spec = read(root / "requirement-spec.md")
    risk = read(root / "risk-analysis.md")
    test_points = read(root / "test-points.md")
    test_cases = read(root / "test-cases.md")
    if not (spec or test_points or test_cases):
        print(f"没有找到产物: {root}")
        return 2

    spec_def = {identifier for identifier, _line in extract_definitions(spec, "requirement_spec")}
    req_def = {identifier for identifier in spec_def if identifier.startswith("REQ-")}
    br_def = {identifier for identifier in spec_def if identifier.startswith("BR-")}
    risk_def = {identifier for identifier, _line in extract_definitions(risk, "risk_analysis")}
    tp_def = {identifier for identifier, _line in extract_definitions(test_points, "test_points")}
    tc_def = extract_definitions(test_cases, "test_cases")

    print(
        "定义: REQ %d | BR %d | RISK %d | TP %d | TC %d"
        % (len(req_def), len(br_def), len(risk_def), len(tp_def), len(tc_def))
    )

    referenced_tps: set[str] = set()
    owners: dict[str, set[str]] = {}
    current = None
    for line in test_cases.splitlines():
        case_heading = HEADING_DEFINITION_PATTERNS["test_cases"].match(line)
        if case_heading:
            current = case_heading.group(1)
        elif re.match(r"^#{1,2}[ \t]+", line):
            current = None
        if current is None:
            continue
        if re.match(r"^可追溯关系[ \t]*[:：]", line):
            referenced_tps.update(ids(line, "TP"))
        for data_id in ids(line, "DATA"):
            owners.setdefault(data_id, set()).add(current)

    registered_gaps = ids(
        "\n".join(GAP_SECTION_RE.findall(test_points) + GAP_SECTION_RE.findall(test_cases)),
        "TP",
    )
    unplanned = sorted(tp_def - referenced_tps - registered_gaps)

    problems: list[str] = []
    if unplanned:
        problems.append("TP 无用例且未在缺口段登记: " + ", ".join(unplanned))
    if tp_def - referenced_tps and not unplanned:
        print("  (已降级为缺口的 TP: " + ", ".join(sorted(tp_def - referenced_tps)) + ")")

    for label, refs, known in (
        ("TP", ids(test_points, "TP") | ids(test_cases, "TP"), tp_def),
        ("REQ", ids(test_cases, "REQ") | ids(test_points, "REQ"), req_def),
        ("BR", ids(test_cases, "BR") | ids(test_points, "BR"), br_def),
        ("RISK", ids(test_points, "RISK") | ids(test_cases, "RISK"), risk_def),
    ):
        dangling = sorted(refs - known)
        if dangling:
            problems.append(f"{label} 引用悬空（未定义）: " + ", ".join(dangling))

    if tc_def:
        declared = re.search(r"实例化为\s*(\d+)\s*条", test_cases)
        if declared and int(declared.group(1)) != len(tc_def):
            problems.append(
                "摘要声明 %s 条，实际 %d 条" % (declared.group(1), len(tc_def))
            )

    for data_id, where in sorted(owners.items()):
        if len(where) > 1:
            problems.append(f"{data_id} 被多个用例共用: " + ", ".join(sorted(where)))

    if problems:
        print("\n待处理:")
        for item in problems:
            print("  - " + item)
        return 1

    print("\n结构一致: 无悬空引用、无未登记 TP、计数一致、DATA 编号唯一")
    print("仍需人工判断语义缺口（断言是否有能产出该数值的步骤、数值是否有可推导容差）。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
