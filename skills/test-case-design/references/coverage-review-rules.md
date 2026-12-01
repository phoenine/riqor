# Coverage Review Rules

Use this reference to review whether executable test cases correctly implement
upstream coverage without redefining it.

Core boundary:

```text
Test Points define required coverage.
Test Cases instantiate required coverage.
Coverage Review checks the mapping between them.
```

## 1. Inputs

Use the available upstream scope:

- Test Points and Coverage Gaps from `test-analysis`.
- Requirement, risk, impact, bug, or acceptance artifacts.
- Existing manual cases.
- Automation inventory from Project Profile automation repositories, when the phase includes
  automation matching.
- Historical regression cases that must be preserved.

Do not invent missing test points during coverage review. Record a gap and hand
back to Test Analysis when required coverage is missing or unclear.

## 2. Coverage Authority

When upstream Test Points exist, they are the coverage authority:

- Every newly generated TC must trace to at least one TP.
- Requirement, risk, impact, bug, and acceptance IDs may be additional
  traceability, but they do not replace TP traceability.
- Requirement references use the Atomic Requirement `REQ-###` IDs carried by
  Test Points. A `REQ-SPEC-*` artifact or upstream Feature ID cannot hide
  partially covered sibling requirements.
- A TC that only traces to a requirement, risk, impact item, bug, or acceptance
  item is treated as `TC without TP` and reviewed as unplanned coverage.

When the active workflow explicitly omits a Test Point phase, the
workflow-defined requirement, risk, impact, bug, or acceptance scope acts as the
coverage authority. `test-case-design` must not silently bypass a required Test
Analysis phase.

## 3. Required Checks

Before finalizing a `test_cases` or `coverage_match` artifact, check:

- Every required TP has at least one TC, existing manual case, automation match,
  or recorded Coverage Gap.
- Every required decision-table rule has at least one executable instance.
- Every required state transition has at least one executable instance.
- Every required equivalence class has a representative value or recorded gap.
- Every required boundary region has representative data or recorded gap.
- Every selected combination has an executable instance or recorded gap.
- Every changed 口径 has all of its reuse entry points enumerated (see §8).
- Every newly generated TC follows the coverage authority rule above.
- Duplicate cases are merged or justified.

## 4. TC Without TP

Treat `TC without TP` as unplanned coverage by default.

Keep it only when one of these applies:

- Existing historical case that must remain in the suite.
- Required bug-regression case for the original failure.
- Acceptance or compliance case required by release scope.
- Evidence shows a real coverage gap that should return to Test Analysis.

Otherwise remove it or mark it as duplicate / invalid coverage.

For a bug-regression case: write the expected result as the FIXED behaviour (it
fails before the fix and turns green after it, with no rewrite), cite the bug id
in 备注 instead of the assertion basis, and anchor 断言依据 to the existing
requirement / business rule the bug violated. Do not mint a new RISK just to host
a case — an id that only exists because a bug was found is a dangling reference
waiting to block the gate.

## 5. Coverage Gap Format

Use explicit, actionable gaps:

```text
Coverage Gap: TP-003 requires minimum-boundary instantiation, but the minimum
Cycle Time value cannot be established from available evidence.
```

```text
Coverage Gap: TC-012 covers role-scope denial behavior but no upstream TP,
requirement, risk, bug, or acceptance item defines that coverage.
```

Do not resolve gaps by guessing values, adding new test points, or silently
expanding case scope.

## 6. Coverage Match Status

Use stable statuses:

| Status | Meaning |
|---|---|
| covered_manual | Covered by an existing or newly written manual case. |
| covered_automation | Covered by automation. |
| partial | Some required coverage is implemented, but part remains uncovered. |
| gap | Required coverage cannot be instantiated or matched. |
| duplicate | Same setup, action, observation, and expected result as another case. |
| out_of_scope | Explicitly excluded by the active workflow scope. |

When both manual and automated coverage exist, record both and prefer automation
for repeatable regression only when the automation directly observes the same
business outcome.

## 7. Review Output

For `test_cases`, summarize coverage in `## 覆盖摘要` and record unresolved
items in `## 覆盖缺口`.

For `coverage_match`, fill the upstream Test Points / Coverage Gaps section and
map each item to existing manual cases, automation, supplement action, or gap.

## 8. 口径复用面枚举（新增或变更一个计算口径时必做）

When a change introduces or alters a 口径 — a date/time conversion, a period
bucketing, a sample basis (mean vs median), a window boundary — the same 口径 is
usually reused by several entry points. Enumerate them BEFORE writing cases and
give each entry point at least one assertion; asserting one entry point proves
only that one path.

| Entry point | What to enumerate and assert |
|---|---|
| 主视图 | 控件取值 → 发出的请求参数 |
| 子视图 / 详情 | 同一口径是否在此复用，是否也有同类控件 |
| 钻取 / 下钻 | 点选数据点后的二级请求参数与实际返回 |
| 导出 / 二次呈现 | 落盘或复制出去的内容里同一字段的取值 |
| 下游窗口语义 | 该参数交给下游接口后的真实区间（含不含目标日 / 目标 bucket） |

Two rules follow from this:

- **参数形状不等于语义。** Asserting that a request parameter equals some time
  string or enum proves only front-end self-consistency. Replay that exact
  parameter against the downstream endpoint and assert the RESULT covers the
  object under test (the entity exists in that window, the clicked day is inside
  the interval, the bucket is hit). Two independent self-consistent assertions
  can both pass while the 口径 as a whole is shifted one unit — each side
  verifies itself and nobody verifies the seam.
- **不要在范围说明 / 执行提示里整类豁免控件。** A line like 「这些过滤与本例无关，
  不追溯其正确性」 removes a whole control class from view. Exempt a single
  assertion instead (e.g. 「行数只与界面可见行一致」) and point explicitly at the
  case that does verify that state.
