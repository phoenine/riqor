# Bug Regression Workflow

Use when the task starts from a bug, issue, fix, or regression request.

**Triggers:** bug or issue ID, fix MR/commit, explicit regression request.

## Outcomes

Primary: bug context, change scope, impact analysis, coverage match, decision,
plan, execution record, report.

Optional: supplement cases, automation, test-management update, or
`optional_skip:Execution:`.

## Deliverable Routing

`outputs/<project>/runs/<run-id>/` is **run state only**. Prefer `agent-next record`.
`python -m tools.run_state` updates a run that already exists there, or pass
`--project-id` / `--runs-root outputs/<project>/runs`. Do not hand-edit `state.json`.

Record `bug_surface:` in Bug Intake `notes[]` for risk classification.
Deliverables live under `outputs/<project>/bugs/<bug>/`, one file per artifact
type; never write them under `runs/`.

| Phase | Template | Artifact type | Destination (example) |
|---|---|---|---|
| Bug Intake | — | — | `bug_surface:` in `notes[]` |
| Change Scope | `change-scope` | `change_scope` | `outputs/<project>/bugs/<bug>/change-scope.md` |
| Impact Analysis | `risk-analysis` | `risk_analysis` | `outputs/<project>/bugs/<bug>/risk-analysis.md` |
| Coverage Match | `coverage-match` | `coverage_match` | `outputs/<project>/bugs/<bug>/coverage-match.md` |
| Decision Gate | — | — | `decision_path:` in `notes[]` |
| Regression Plan | `regression-plan` | `regression_plan` | `outputs/<project>/bugs/<bug>/regression-plan.md` |
| Regression Plan (supplement) | `test-cases` | `test_cases` | `outputs/<project>/bugs/<bug>/test-cases.md` |
| Execution | `execution-record` | `execution_record` | `outputs/<project>/bugs/<bug>/execution-record.md` |
| Regression Report | `regression-report` | `regression_report` | `outputs/<project>/bugs/<bug>/regression-report.md` |

When execution cannot run, close the Execution gate with
`optional_skip:Execution:` and let the report state a `blocked` conclusion that
names the skip note and the missing prerequisite. The report requires
`regression_plan`; `execution_record` is an optional input, so an unexecutable
regression still has a legitimate closing path.

## Lazy-load phase docs

Read **only** the current phase file. Resolve its path:

```bash
python -m tools.phase_doc --entry bug-regression --phase "<phase>"
```

List all phase paths: `python -m tools.phase_doc --entry bug-regression --list-phases`

Set `state.workflow` to `workflows/bug-regression/README.md` for new runs.

| # | Phase | Doc |
|---|---|---|
| 1 | Bug Intake | `phases/01-bug-intake.md` |
| 2 | Change Scope | `phases/02-change-scope.md` |
| 3 | Impact Analysis | `phases/03-impact-analysis.md` |
| 4 | Coverage Match | `phases/04-coverage-match.md` |
| 5 | Decision Gate | `phases/05-decision-gate.md` |
| 6 | Regression Plan | `phases/06-regression-plan.md` |
| 7 | Execution | `phases/07-execution.md` |
| 8 | Regression Report | `phases/08-regression-report.md` |
