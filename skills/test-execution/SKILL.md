---
name: test-execution
description: Plan confirmed test runs, execute Project Profile-selected runners, normalize JUnit evidence, and produce traceable execution records. Use for manual or automated test execution and result collection, not for designing cases or deciding automation suitability.
---

# test-execution

Use this Skill after test scope and executable cases are ready. `automation`
classifies and implements automation; this Skill owns the execution boundary and
evidence normalization.

Read [references/execution-contract.md](references/execution-contract.md) before
running cases or interpreting runner output.

Deeper references, read only when the run needs them:

- `references/manual-execution.md` when executing cases by hand, one by one,
  with evidence per step.
- `references/repo-oracle-verification.md` when the only oracle is repository
  code.
- `references/migration-case-verification.md` when verifying migrated cases.
- `references/performance-baseline-sampling.md` when there is no old-version
  baseline to compare against.
- `references/file-import-endpoint-verification.md` when a case exercises an
  import or upload endpoint.
- `references/chart-canvas-ui-case-verification.md` when the UI under test is a
  canvas chart.
- `references/angular-devextreme-admin-ui-automation.md` when the admin UI is
  Angular plus DevExtreme.
- `references/agent-runtime-security-case-verification.md` when the run must
  prove credentials do not leak and instruction files are not poisoned.
- `references/deployed-artifact-verification.md` when the acceptance scope IS
  the deployed topology: cross-service links, multi-replica safety, live data
  contracts, or a guard no real data triggers.
- `references/frontend-fix-deployment-verification.md` when the fix lives in the
  frontend layer and must be proved in a deployed environment rather than on a
  branch.
- `references/agent-chat-ui-case-verification.md` when the UI under test is an
  LLM chat surface (streaming, markdown/chart rendering, tool calls).

## Workflow

1. Resolve repository, immutable revision, selector, command, environment, and
   report paths from the Project Profile and implementation artifact. Do not
   infer credentials or commands.
2. Preview scope, side effects, cleanup, target environment, and expected
   evidence. Obtain confirmation immediately before shared-environment
   execution or shared-data mutation. A case that needs several gated actions
   (inject rows, run a write-capable CLI, restore) goes into one ask that
   enumerates every gated step with its revert, not one ask per command: a
   blocked call can land between a mutation and its measurement, and each
   timeout leaves the environment mid-state. When shared state is already
   changed and the next call is gated, restate the unrestored state explicitly
   (each changed object, its live value, the revert command). Price the revert
   as a second execution of the same path, so the ask states the doubled side
   effect.
3. Run the narrowest declared selector. Preserve the exact command, exit code,
   revision, start/end time, JUnit XML, logs, and attachments.
4. Normalize JUnit results into the execution record. Every flag below is
   required (`--infrastructure-error` is the only optional one):

   ```bash
   python skills/test-execution/scripts/normalize_junit.py \
     --junit <junit.xml> --cases <cases.yaml-or-dir> \
     --output outputs/<project>/runs/<run-id>/artifacts/<execution-record>.md \
     --entry <entry> --project-id <project-id> --environment <environment> \
     --repository <repository> --revision <sha> \
     --command "<exact command>" --exit-code <code> \
     --started-at <iso8601> --ended-at <iso8601>
   ```
5. Validate the generated `execution_record` and traceability before reporting
   results or drafting bugs. Both validators treat angle brackets as unresolved
   placeholders: a recorded command written as `bootstrap <ckpt> --apply` fails
   with `unresolved template placeholders`. Record concrete literals and re-run
   the validators after any wording change.

## Manual execution

When the user runs cases by hand instead of through a runner, do not enter
automation phases. Read
[references/manual-execution.md](references/manual-execution.md) before the
first case: probing the deployed environment, reading live container config and
rolling logs, verifying the deployed image tag against the acceptance baseline,
running in-container probes through base64 stdin, and recording the per-case
verification command. Record each command immediately after its verdict, never
batched; a user-directed step skip yields a partial verdict with the gap
recorded, not a block.

Domain-specific evidence shapes live in references: chat/LLM UIs,
canvas charts, file-import endpoints, Angular plus DevExtreme screens, repo
oracles, migrations, performance baselines, and credential/instruction-file
security. Read the matching one before judging — e.g. a canvas chart has no
readable DOM nodes, so read the chart library's own option; a missing control
must be checked against the request log before it is called a defect.

## Reporting counts

- When a conclusion contains a quantity ("two skills", "three records"), name
  each item and its one-line role in the body. A quantity is not an inventory,
  and users ask for the list immediately.
- When asked which cases were executed, do not answer from memory: extract the
  `### TC-###` headings from `test-cases.md`, join them with the execution
  record's `ER` lines, and report three buckets — measured on this build,
  old-build conclusion not yet re-verified, not run. A single "N of M" reads as
  higher progress than it is. Parse `| ER-` rows by splitting on `|` and taking
  columns 2 and 3 (the record also contains group rows and other shapes); align
  the parsed count with the highest ER id before claiming the count is complete.

## Boundaries

- Never infer `passed` from process exit code alone.
- Missing planned cases are `not_run`, never passed.
- JUnit `<failure>`, `<error>`, and `<skipped>` remain distinct.
- A runner crash is `infrastructure_error`; it is not a product failure.
- Do not retry failed tests automatically. A retry requires an explicit reason
  and both attempts remain evidence.
- Do not create external bugs or reports; route the normalized record to
  `reporting` and the selected issue-tracker Skill.
