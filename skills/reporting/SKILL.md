---
name: reporting
description: Reporting and closeout skill for agent-next. Use when producing feature test reports, regression reports, acceptance reports, run summaries, bug report drafts, traceability summaries, exit criteria evaluations, or follow-up action lists.
---

# reporting

Use this skill to produce concise reports and closeout records from completed
workflow phases.

## Phase Context

Use the route and blockers already returned by `agent-next explain`; do not
reopen the workflow index, selected README, or full Stage Gate audit guide.
If no routed Run exists, return to `agent-next` to create one.

Read [references/report-structure.md](references/report-structure.md) before
drafting a report: section order, evidence placement, and what must not be
summarized away.

## Terms and revision discipline

- **Use the field's words or the product documentation's; never invent a term.**
  Confirm what the site calls things before writing (a shift is "day 07:30-18:00",
  not an invented "shift bucket"), list a glossary at the top, and when no source
  exists, describe it in the site's own words rather than coining a short label.
- **Rewrite the whole document rather than stacking retractions.** By the third
  round the conclusion has often changed (level, counts, mechanism); layering
  "withdrawn ①②" leaves two opposite conclusions in one document and the user
  will say "delete what is wrong". After rewriting, `grep` the old terms and
  conclusions to prove zero residue.
- **Do not bulk `str.replace` terms across prose**: it leaves glued sentences and
  duplicated section numbers. Re-read the affected sections or rewrite them.
- When deleting an old conclusion, fix every place that cites it in the same round:
  the summary numbers, the level table, the evidence index, downstream tickets.

## Bug report drafts

- **Draft-only by default.** Unless the user says "file it", the product stops
  locally (`<scope>/findings/zentao-<NNN>-draft.md` for a finding, the
  `bug-report` artifact for a formal record). Tickets created before such an
  instruction keep their numbers; report the order of events and let the user decide.
- **Ownership and evidence must be checkable.** When asked "frontend or backend",
  add a 【归属】 line with a criterion resolved to repository `file:line`; without
  a line number, do not conclude ownership. Label each conclusion's source
  (environment, inference from local code) and never present one environment's
  numbers as another's.
- **A local finding document and a ticket body are different documents.** The
  six-part shape (what the problem is, how to reproduce with cleanup, expected vs
  actual, blast radius, suggested fix including what not to do, severity) is for
  the local document a developer reproduces from. A ticket body follows the
  product's own style and is an order of magnitude shorter: read a recent real
  ticket first, copy its skeleton and length, and do not paste the six parts in.
- **No relative placeholders** (`D`, `D-1`, `T+1`): write concrete dates. Titles
  state the date plus the phenomenon the user saw, never an internal label.

## Inputs

- Upstream artifacts and artifact metadata.
- Traceability chain.
- Execution evidence.
- Issue or bug records.
- Exit criteria, release decision, or regression decision.

## Outputs

Workflow-specific closeout records this skill writes (each maps to one template
and artifact type):

- Feature-testing closeout (`run_summary` via `run-summary` template). The
  business term *feature test report* refers to this closeout content; there is
  no separate `feature_test_report` artifact type.
- Regression report (`regression_report` via `regression-report` template).
- Acceptance report (`acceptance_report` via `acceptance-report` template).
- Bug report draft (`bug_report` via `bug-report` template).

Consumed inputs — owned by another skill, never produced here:

- Execution evidence (`execution_record`) is produced by `test-execution`.
  Consume its normalized record; do not reinterpret raw console output as
  authoritative or count `blocked`, `skipped`, `not_run`, or
  `infrastructure_error` as passed.
- Automation classification (`automation_classification`) is produced by
  `automation`. Consume the routing decision it records; do not re-decide
  API / Web / manual routing inside a report.

Supporting outputs (sections within closeout artifacts or run state):

- Traceability summary (`traceability[]` and/or run summary sections).
- Follow-up owners and actions (run summary or `notes[]`).

## Feature Testing Closeout

In `feature-quality`, produce the closeout with the `run-summary` template only:

```bash
python -m tools.copy_template \
  --run-id <run-id> \
  --template run-summary \
  --producer-phase "Optional Test Report" \
  --artifact-id RUN-SUMMARY-001 \
  --destination outputs/<project>/features/<feature>/run-summary.md
```

Stage gates check artifact type `run_summary`, not a separate feature test
report type.

## Templates

Create report assets with `tools/copy_template.py`:

This lists the templates reporting works with, not the ones it owns:
`execution-record` belongs to `test-execution` and `automation-classification`
to `automation`. `reporting` writes only `run-summary`, `regression-report`,
`acceptance-report`, and `bug-report`.

| Template | Artifact type | When |
|---|---|---|
| `execution-record` | `execution_record` | Manual / automation execution evidence |
| `bug-report` | `bug_report` | Confirmed failure draft before external sync |
| `run-summary` | `run_summary` | Feature-testing closeout (feature test report) |
| `automation-classification` | `automation_classification` | API / Web / manual routing decision |
| `regression-report` | `regression_report` | Bug-regression closeout |
| `acceptance-report` | `acceptance_report` | Release-acceptance closeout |

## Do Not

- Do not invent pass/fail evidence.
- Do not mark a workflow complete when required gates are not satisfied.
- Do not create or update external platform records; use the Project
  Profile-selected integration Skill.
- Do not hide unresolved questions, skipped scopes, or accepted known issues.
