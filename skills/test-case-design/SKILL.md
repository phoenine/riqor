---
name: test-case-design
description: Detailed test case design, maintenance, and coverage matching skill for agent-next. Use when generating executable test cases, matching existing cases, supplementing case coverage, or maintaining test case traceability.
---

# test-case-design

Use this skill to create, match, or maintain executable test cases after
upstream requirement, risk, impact, or acceptance scope is available.

Core boundary:

```text
test-analysis determines coverage.
test-case-design implements coverage.
test-case-design may detect gaps, but must not silently redefine coverage.
```

## Required Reading (mandatory before writing cases)

Read these in order every time you generate or supplement test cases:

1. Use the current phase and blockers already returned by `agent-next explain`;
   do not reopen router documents or the full Stage Gate audit guide.
   If no routed Run exists, return to `agent-next` to create one.
2. **`references/test-case-design-methodology.md`** — TP-to-TC instantiation,
   representative data, split/merge, expected-result, and gap rules.
3. **`references/coverage-review-rules.md`** — TP-to-TC coverage checks,
   unplanned coverage handling, and coverage match statuses.
4. **`references/case-writing-rules.md`** — title format, business language,
   validity rules. Record this path in `knowledge_used` before writing cases.
5. `templates/artifacts/test-cases.md.tmpl` for heading and field layout, and
   `references/test-case-examples.md` when the expected case shape is unclear.
6. `references/manual-test-data-kit.md` when the deliverable includes manual
   test data: file shapes, size risks, and what must not be clicked.
7. From the repository root, run
   `python skills/test-case-design/scripts/audit_case_traceability.py <artifact-dir>`
   on the completed case set. It reports dangling references, uncovered test
   points, summary count drift, and duplicate `DATA-` IDs.

Do not write test cases from memory or chat prose alone. The reference defines
the required title format and forbids API parameter names in titles.

When test points are available, treat them as the coverage authority. Generate
cases to instantiate those test points with representative data, executable
steps, observable expected results, and TP-to-TC mapping.

If the active workflow includes Test Analysis / Test Points, new case generation
requires upstream test points. Do not silently bypass a required Test Analysis
phase. Requirement, risk, impact, bug, and acceptance IDs may be additional
traceability, but they do not replace TP traceability.

If the active workflow explicitly omits a Test Point phase, use the
workflow-defined requirement, risk, impact, bug, or acceptance scope as the
coverage authority.

For bug regression Coverage Match, consume Test Points / Coverage Gaps from
`test-analysis` as upstream scope. Match them to existing manual cases and
automation; do not redefine the scope during matching.

## Case Generation Workflow

1. Read `references/test-case-design-methodology.md`,
   `references/coverage-review-rules.md`, and `references/case-writing-rules.md`.
2. Record knowledge use:

```bash
python -m tools.run_state \
  --run-id <run-id> \
  --knowledge-used path=skills/test-case-design/references/test-case-design-methodology.md,purpose=tp-to-tc-instantiation-rules \
  --knowledge-used path=skills/test-case-design/references/coverage-review-rules.md,purpose=tp-to-tc-coverage-review \
  --knowledge-used path=skills/test-case-design/references/case-writing-rules.md,purpose=case-title-and-format-rules
```

3. Validate upstream context: TP is authoritative coverage scope; requirement,
   risk, source evidence, and knowledge are supporting execution context.

4. Instantiate TP technique and coverage intent into representative data,
   executable scenario, and observable expected result. Record Coverage Gap
   instead of guessing missing values, rules, states, roles, or expected
   behavior.

5. Split, merge, and deduplicate cases so each case validates one primary
   business outcome. Prefer one behavior model plus `DATA-###` parameter rows
   over one TC per input value, but merge only when setup, operation path,
   observation surface, expected result, assertion basis, priority, and
   traceability are materially the same. Every parameter row must be separately
   executable and reportable.

6. Create the file from template (never blank files, never `runs/`). **Machine
   validation rejects hand-written Markdown** — the file must have YAML
   template sections from `copy_template.py`; identity and lineage stay in the Run Artifact record:

```bash
python -m tools.copy_template \
  --run-id <run-id> \
  --template test-cases \
  --producer-phase "<phase>" \
  --artifact-id TC-SET-001 \
  --destination outputs/<project>/bugs/<bug>/test-cases.md
```

7. Write cases using **`### TC-001：业务描述`** headings (full-width colon `：`
   or half-width `:` both parse). Do not use `VC-01`, `VERIFY-`, or markdown
   `#` section titles as case IDs.

8. Review TP-to-TC coverage before marking the phase complete:

- Every required TP has at least one TC or Coverage Gap.
- Coverage summaries retain the Atomic Requirement IDs carried by upstream Test
  Points, so partial coverage cannot be hidden behind a `REQ-SPEC-*` artifact or
  upstream Feature ID.
- Required decision rules, transitions, equivalence classes, boundary regions,
  and selected combinations are instantiated or recorded as gaps.
- When upstream test points exist, every newly generated TC traces to at least
  one TP. Requirement, risk, impact, bug, and acceptance IDs may be additional
  traceability only.
- When the workflow explicitly omits a Test Point phase, every newly generated
  TC traces to the workflow-defined requirement, risk, impact item, bug, or
  acceptance item that acts as the coverage authority.
- No duplicate case covers the same setup, action, and expected result without
  a reason.
- Every expected result has a matching `断言依据` entry in `<type> | <source>`
  form. Tester-derived checks remain `risk_derived` or `hypothesis`; they are
  not presented as requirement assertions.
- The type is bound to a source prefix by the validator, so settle the column
  before drafting. In a bug-regression run there is no `REQ-###`, `BR-###`, or
  `TP-###`: the only types whose prefix check can pass are
  `contract | <document, endpoint, or path:line locator>` — use it for the
  ticket's own stated expectations, quoting its section or step number — and
  `risk_derived | RISK-###` for the tester's own inference. `requirement |
  <ticket number>` and `business_rule | <interface path>` both fail
  `validate_test_cases.py`; retrofitting the column per row is the usual cause
  of a late red.
- Unplanned `TC without TP` is preserved only when justified by historical,
  bug-regression, acceptance, or coverage-gap evidence.

9. Validate before marking the phase complete:

```bash
python -m tools.validate_test_cases --case-file <path-to-case-file>
python -m tools.traceability_lint --state outputs/<project>/runs/<run-id>/state.json
```

10. Fix all validation and traceability errors; then run `stage_gate.py`. Never
    silently replace a dangling ID, even when a nearby ID looks likely.

## Coverage Sanity Check

Before writing or supplementing cases:

- If test points exist, check that each planned new case traces to at least one
  TP and does not silently add coverage outside them.
- If no test points exist, confirm the current workflow explicitly allows direct
  case generation from requirement, risk, impact item, bug, or acceptance scope.
- If a test point has an obvious internal gap, report `Coverage Gap` and ask for
  test analysis to be updated instead of inventing new test points.

Example:

```text
Coverage Gap: TP-007 declares Boundary coverage, but its Coverage Intent only
mentions the minimum boundary. Return to Test Analysis to confirm maximum and
out-of-range coverage before generating extra cases.
```

## Before declaring a coverage gap

Search in this order and name the surface you searched in the artifact — a `gap`
verdict is only credible with its search recorded:

1. Per-component risk reports under the project's release `risks/` tree; they
   often already name the failure mode with code lines and repro steps.
2. Historical manual cases under `acceptance-tests/{cases,pages}` — match on the
   page or component, not on the bug subject.
3. Recent feature suites under `features/*/test-cases.md`.
4. Automation repositories from the Project Profile, grepping the service prefix
   and component name; exclude `.venv/`, `site-packages/`, and `.pytest_cache/`
   first, and do not count a shared prefix constant as a case.

Two rules change the verdict: a risk report is risk identification, not coverage
(store `gap` and cite its repro steps as the assertion basis), and when one entry
of a risk list *is* the defect under regression, call it the target of this fix
and keep the sibling entries in the regression set as open risks.

## Preconditions name the acceptance environment

A precondition fixes where the assertion is proven, so it must name what the
acceptance target demands. Assertions whose value is the deployed topology
(cross-service links, multi-replica safety, live data contracts) require the
deployment; only genuinely contract-level assertions (ID encoding, wire format,
fixed routing) may use a build or repository environment. A self-provisioned
stand-in (temporary database, mock MQ, offline unit) is admissible only for the
contract class, and the case must say so. Scan preconditions as one sequence
across a scope: drifting from deployment to stand-in part-way through silently
turns acceptance into dev self-regression.

## Input boundaries must be reachable

Before writing a case whose trigger is an empty selection, empty body, or invalid
value, prove the input can reach the API from the product UI (`git grep` the i18n
key or the handler). A client handler that alerts and never issues the request
makes the case unreachable: do not write it — record the scenario as
client-blocked with `file:line` and the prompt text, so nobody re-adds it or
reports the missing validation as a defect.

## Removing a case is a cross-artifact edit

Deleting a case touches the case block, the count sentence in the summary, the
TP coverage range, the risk-analysis traceability column, and the execution-record
row that ran it. The traceability lint counts ids even inside prose: rewriting the
row as `ER-053 (was TC-011, removed)` still fails with `TC-011 NOT FOUND`. Drop
the number and describe the case by its title, keep the row with the verdict
`record retained, not judged`, and state in the record which case was removed.

## Restoring scope from a snapshot

When the user re-opens a scope that was deleted, that is the inverse of a deletion,
not a redesign: take the case block verbatim from the artifacts' backup snapshot
(`.backup-<reason>-<date>/`), keep its `断言依据` locators and traceability line,
and cascade the restore through the same five places plus the summary counts and
the run summary. Never retype from memory — the contract locators drift.

## Is this case worth keeping?

Answer with the case's unique assertion surface, not with how hard it was to
write: list the assertions only this case makes (a sign direction, one quadrant's
mapping, one boundary), compare against the cases covering the same rule, and fold
it into a decision table when the surface is a subset.

## Title Rules (summary)

Full rules live in `references/case-writing-rules.md`. Quick checks:

| Wrong | Right |
|---|---|
| `VC-01: ignore3xRule=true → Records 减少` | `TC-001：开启三倍基线过滤后参与计算的周期数应减少` |
| `TC-001：fetch_cycle_times 返回过滤结果` | `TC-001：勾选周期少于三倍基线后基线计算排除离群周期` |
| `TC-002：ignore3xRule=false 不受影响` | `TC-002：未勾选三倍基线过滤时周期统计结果与修复前一致` |

Titles describe **observable business outcomes**, not API flags, SQL, or code
symbols. Prefer titles that state the business condition, object, and expected
result; avoid using “验证 / 测试 / 检查 / 评估” as the main predicate when a
more specific outcome can be named.

## Inputs

- Requirement specification.
- Risk analysis or impact analysis.
- Test points.
- Existing manual cases or coverage inventory.
- Execution scope and environment, when needed for executable case design.

## Outputs

- Detailed test case document (`test_cases` via `test-cases` template).
- Coverage match document (`coverage_match` via `coverage-match` template).
- Matched case list.
- Coverage summary and gaps.
- Traceability to requirement, risk, impact, and test point IDs.

## Bug Regression Output Routing

Use the Deliverable Routing context already loaded by the router for `{root}`
paths and templates. Never place deliverable Markdown under `runs/`.

## Do Not

- Do not skip `references/case-writing-rules.md` when generating cases.
- Do not use `VC-` / `VERIFY-` headings or API parameter names in case titles.
- Do not create cases before upstream requirement/risk/impact context exists.
- Do not create cases before upstream test points when the active workflow
  includes a Test Analysis / Test Points phase.
- Do not silently redefine test scope when test points exist; report coverage
  gaps instead.
- Do not write cases for unreachable or unobservable behavior.
- Do not use vague expected results such as “system works normally” or
  “data is correct”; expected results must be observable and deterministic.
- Do not optimize for TC count or create one case per data value when a
  reportable parameter set proves the same behavior model.
- Do not label tester-derived security, reliability, performance, or
  compatibility hypotheses as PRD requirements.
- Do not write deliverable Markdown under `runs/`; `runs/` is for state only.
- Do not sync cases to a test-management platform; use `zentao-sync`.
- Do not execute automation; use `automation`.
