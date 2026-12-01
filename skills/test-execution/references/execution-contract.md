# Execution contract

Canonical statuses:

| Status | Meaning |
|---|---|
| `passed` | All represented executions passed |
| `failed` | At least one product assertion failed |
| `blocked` | A prerequisite prevented meaningful execution |
| `skipped` | Runner intentionally skipped the case |
| `not_run` | Planned case has no runner result |
| `infrastructure_error` | Harness, collection, environment, or transport failed before a trustworthy product assertion |

For parameterized executions sharing one `AUTO-###`, aggregate conservatively:
`infrastructure_error > failed > blocked > skipped > passed`. One passing row
cannot hide an unexecuted or skipped row.

Every automated result must resolve to a known `AUTO-###` from the supplied YAML
case inventory. That inventory carries `TC-###`, `TP-###`, requirement, rule,
risk, question, and dataset provenance. Unknown result IDs and duplicate case
definitions are contract errors.

JUnit is evidence, not the decision itself. Preserve its path and runner
command. `reporting` computes summaries only from normalized statuses and must
not count `blocked`, `skipped`, `not_run`, or `infrastructure_error` as passed.

Manual executions add one status convention: `partial` — assertions that could
run all passed, but one assertion or DATA row lacks a live environment (or was
skipped on user direction) and is covered by code-path verification plus a
recorded environment gap. `partial` is a legitimate final verdict for a
manual case, not a defect in the record; the uncovered branch stays visible in
the row's evidence column. A manual case with a code-level flaw discovered in
its own backup/observability channels (e.g. a promised recovery channel
disabled by config) is still `partial`/`passed` for its own assertions, with
the flaw recorded as a FINDING row — findings never silently downgrade the
case verdict, nor does a passing verdict swallow the finding.
