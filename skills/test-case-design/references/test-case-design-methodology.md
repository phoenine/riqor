# Test Case Design Methodology

Use this reference to instantiate upstream test points into executable test
cases.

Core principle:

```text
test-analysis determines coverage.
test-case-design implements coverage.
```

Test cases must not silently redefine coverage. Requirement, risk, source
evidence, and knowledge are supporting execution context. Test Points are the
authoritative coverage scope when they exist.

If the active workflow includes Test Analysis / Test Points, new case generation
requires upstream test points. If the workflow explicitly omits a Test Point
phase, the workflow-defined requirement, risk, impact, bug, or acceptance scope
acts as the coverage authority.

## 1. Lifecycle

Convert upstream coverage into executable cases:

```text
Test Point / Coverage Gap
  -> Validate TP Context
  -> Read Technique and Coverage Intent
  -> Select Representative Data
  -> Build Executable Scenario
  -> Split or Merge Cases
  -> Write Observable Expected Results
  -> Deduplicate
  -> Review TP-to-TC Coverage
```

If a required value, rule, transition, data shape, or expected behavior cannot
be established from available evidence, record `Coverage Gap` or `Open
Question`. Do not invent test data or expand scope.

## 2. Technique Instantiation

Instantiate the technique selected by `test-analysis`; do not re-select the
technique unless the test point is internally inconsistent.

| TP Technique | Case responsibility |
|---|---|
| Equivalence Partitioning | Pick representative values for each required valid and invalid class. |
| Boundary Value Analysis | Pick boundary-near values such as min-1, min, min+1 or max-1, max, max+1. |
| Decision Table | Create at least one executable instance for each required rule. |
| State Transition | Create initial state, trigger action, and observable target state for each required transition. |
| Scenario | Convert basic, alternative, and recovery flows into business steps. |
| Combination Analysis | Instantiate the high-value combinations already selected by test points. |
| Regression / Error Guessing | Reproduce the original failure condition and nearby risk conditions. |
| Risk-based Testing | Prioritize case order and depth by risk; do not create extra scope without a TP or gap. |

Concrete data belongs in test cases. Coverage class and coverage intent belong
in test points.

## 3. Representative Data

Choose the smallest data set that proves the intended business outcome.

Rules:

- Use source-backed limits, options, states, roles, and relationships.
- Prefer realistic product data over artificial values.
- Include invalid data only when a real user, API, integration, configuration,
  or business process can attempt it.
- Keep data stable and repeatable enough for manual execution or later
  automation.
- If the value is unknown, record a gap instead of guessing.

Examples:

```text
TP class: valid range 10-300
TC representative values: 100, 9, 301
```

```text
TP boundary: minimum Cycle Time
TC representative values: min-1, min, min+1 after the minimum is confirmed.
```

## 4. Case Granularity

One case should validate one primary business outcome.

Keep continuous steps in one case when they serve the same outcome and share
the same setup, action path, and expected result.

Split cases when any of these differ materially:

- Primary risk.
- Failure reason.
- Preconditions or starting state.
- Actor, role, scope, or data ownership.
- Expected result.
- Test surface, such as UI vs API vs data verification.
- Recovery behavior.

Avoid over-splitting single business actions into separate input, click, and
save cases. Avoid over-merging create, edit, execute, disable, and delete into
one large case unless the test point explicitly defines an end-to-end scenario.

## 5. Split, Merge, and Deduplicate

Use parameterized or data-driven cases only when the setup, operation path,
observation surface, expected result, assertion basis, priority, and
traceability are materially the same. A parameter row must be independently
executable and reportable so a partial failure can be attributed to one data
condition.

When a case is parameterized, multi-combination, or data-heavy, put the data in
the `测试数据` field and give each row a stable `DATA-###` ID. Keep the case ID in
the standard `TC-###` form; the behavior name belongs in the title. Keep single
simple values in steps when that is clearer.

Prefer separate cases when:

- One value succeeds and another fails.
- Expected messages or state changes differ.
- Different evidence or risk IDs must be traced.
- One case is P0/P1 and another is lower priority.

Merge or remove duplicates when two cases have the same traceability, setup,
action, observation, and expected result.

When preserving historical cases, mark them as existing coverage instead of
renumbering or rewriting them unnecessarily.

## 6. Expected Results

Expected results must be observable and deterministic.

Every numbered expected result has one numbered `断言依据` entry with the same
index:

```text
1. requirement | REQ-005
2. business_rule | BR-003
3. hypothesis | RISK-024 / TP-043
```

Use these stable assertion types:

| Assertion Type | Meaning | Source expectation |
|---|---|---|
| `requirement` | Explicit normative product behavior | Exact Atomic Requirement ID (`REQ-###`) |
| `business_rule` | Explicit business rule | Exact Business Rule ID (`BR-###`) |
| `contract` | An in-scope API, compatibility, or implementation contract | Exact document, API, version, section, path, or symbol locator |
| `risk_derived` | Check derived from an accepted Risk / Test Point | `RISK-###`, `TP-###`, or both |
| `hypothesis` | Exploratory tester-derived proposition not yet normative | `RISK-###`, `TP-###`, or `Q-###` plus the proposition's context |

Assertion source describes why the expected result is justified; it is not the
execution evidence collected after running the case. Do not relabel a useful
security or performance hypothesis as a requirement merely to make it release
blocking. If a hypothesis needs a new product obligation or threshold, return
it upstream as a Risk, Coverage Gap, or Open Question first.

A failed case does not determine defect class by itself. A mismatch with a
clear requirement, business rule, or contract is a candidate implementation
defect; an ambiguous or conflicting source is a requirement gap; a failed
`risk_derived` or `hypothesis` assertion is an observation or finding that
requires triage.

Avoid vague expectations:

```text
System works normally.
Data is correct.
Save succeeds.
```

Prefer concrete observations:

```text
After saving, the page still shows Cycle Time as 10 seconds.
Reopening the configuration shows Cycle Time remains 10 seconds.
```

Observation level follows the test entry:

| Test entry | Default observation |
|---|---|
| UI | Visible UI state, persisted page value, user-facing message, business downstream result. |
| API | HTTP status, response field, documented error, persisted business state. |
| Data / integration | Queryable record, job output, integration payload, downstream business result. |

Do not assert internal implementation details such as SQL updates, Redis keys,
React state, private method calls, or framework bindings unless the case type is
explicitly API, data, integration, or component-level and the risk requires it.

## 7. Gap Handling

Report a gap instead of guessing when:

- A TP requires boundary instantiation but the boundary value is unknown.
- A TP references a decision rule but the rule condition or expected outcome is
  missing.
- A TP requires a state transition but the supported entry or initial state is
  unclear.
- A TP requires a role, scope, or ownership combination not supported by
  available evidence.
- A TC appears necessary but has no upstream TP, risk, requirement, bug, or
  acceptance item.

Gap format:

```text
Coverage Gap: TP-003 requires minimum-boundary instantiation, but the minimum
Cycle Time value cannot be established from available evidence.
```

Do not silently add new test points or redefine the scope while writing cases.

## 7.5 Downstream of a D-### decision

When the user adjudicates upstream implementation-difference items (D 表裁决)
AFTER test cases already exist, the ruling does not end at the test-point doc:

- New TP rows minted for rulings like 「都需要验证」/「分别设计」/「体现在测试
  点中」 must each reach at least one TC (or a recorded Coverage Gap) — check the
  覆盖摘要 table of the existing `test-cases.md` for the new TP IDs and extend
  the mapping rows, else the phase's coverage claim is stale.
- Keep the ruling visible at BOTH layers: the case's 可追溯关系 cites the TP;
  the TP cites the D-### in its 依据 column. Never cite a D-### directly in a
  case — D IDs are not in the lint registry, so they only survive inside
  TP/REQ/RISK rows that already exist.
- Re-run `validate_test_cases.py` + `traceability_lint.py` + gate after the
  extension, the same three-chain check as the original authoring pass.

## 8. Coverage Review

Before finalizing cases, apply `coverage-review-rules.md`.

At minimum:

- Every required TP has at least one TC or a recorded Coverage Gap.
- Required decision rules, state transitions, equivalence classes, boundary
  regions, and selected combinations are instantiated.
- When upstream test points exist, each new TC traces to at least one TP.
- When the workflow explicitly omits a Test Point phase, each new TC traces to
  the workflow-defined requirement, risk, impact item, bug, or acceptance item.
- Duplicate or unplanned cases are removed, preserved with a reason, or sent
  back as Coverage Gap.
