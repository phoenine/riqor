---
name: pytest-yaml-api
description: Bootstrap, generate, validate, and execute traceable YAML-driven API automation projects using the rigorpath-api-test runtime. Use when API test points or cases should become executable automation, or when a new API automation repository is requested.
---

# pytest-yaml-api

Use this implementation Skill only after `automation` classifies coverage as
API automation and the active Project Profile selects this Skill or explicitly
selects the `rigorpath-api-test` runtime.

## Required inputs

- Verified API contract or observed request evidence. Never invent routes.
- `test_points` and `test_cases`; retain their exact IDs.
- Requirement, business-rule, risk, question, and dataset IDs used as assertion
  sources.
- Target repository and environment policy from the Project Profile.

Read [references/framework-contract.md](references/framework-contract.md) before
bootstrapping a repository. Read [references/case-contract.md](references/case-contract.md)
before generating or changing YAML cases. Read
[references/evidence-package.md](references/evidence-package.md) when the deliverable
must carry assertion-level evidence, and [references/readonly-guard.md](references/readonly-guard.md)
before any write against a shared environment.

## Workflow

1. Classify the requested operation as `bootstrap`, `generate`, `validate`, or
   `execute`. A request may include more than one operation.
2. For `bootstrap`, confirm that no declared API automation repository already
   provides the required capability. Read the runtime URL and immutable tag or
   commit from `integrations.api_automation.config`, preview the target, then run
   `agent-next prepare-automation --project <profile> --classification-artifact
   <id> --test-cases-artifact <id> --implementation-artifact <id> --run-id
   <run>`.
   Core reads this Skill's `provider.yaml`, resolves the Project Profile once,
   and invokes the declared local scaffold plus install commands only when the
   classification contains an `A0/A1` API or hybrid case. When invoking the
   script directly outside the Agent-next lifecycle, pass explicit
   `--destination`, `--project-name`, `--runtime-url`, and `--runtime-revision`
   arguments.
   The script refuses a
   non-empty destination and never overwrites files; `--install` uses `uv sync`
   to fetch the pinned runtime into the generated project's virtual environment.
3. For `generate`, map one behavior model to one `AUTO-###` case. Prefer datasets
   over duplicating structurally identical cases. Copy source IDs and assertion
   provenance into the YAML; do not silently promote a hypothesis to a
   requirement assertion.
4. For `validate`, run the runtime contract validator before collection or
   execution. Any malformed YAML, unknown field, duplicate AUTO ID, missing
   environment declaration, or dangling traceability reference is an error.
5. For `execute`, resolve credentials only from the declared environment and
   ask for confirmation immediately before shared-environment or shared-data
   mutation. TLS verification remains enabled by default.
6. Produce an `automation_implementation` artifact with generated files,
   source coverage, validation evidence, execution boundary, and gaps.

## Assertion discrimination: what wrong implementation could still pass?

A green run is not evidence. Before writing an assertion, ask what an incorrect
implementation would return that this assertion still accepts.

- **Compare collections, not the first element or the length.** Comparing
  `page2[0] != page1[0]` passes `[1,2,3]` vs `[4,2,3]`: middle duplicates and a
  dropped tail are invisible. Walk every page and check the total, the
  de-duplicated count, and both ends.
- **Iterate everything, not `days[0]`.** `days[0] > -1` misses `-0.5` and admits
  booleans. Collect the offenders and assert the list is empty:
  `bad = [(i, d) for i, d in enumerate(days) if d["actual_jph"] < 0]` →
  `expect(bad).equal_to([])`, so a failure names every violation.
- **A universal assertion over an empty set is vacuously true.** "Every row
  matches" passes when there are no rows. First assert the filter actually hit
  something (`len(rows) > 0`, with a message saying which data to prepare), then
  assert the content — never the other way round. Same for `all(...)` and "no row
  violates X". Self-check: run the assertions against an empty response; whatever
  still passes has no discriminating power.
- Data may genuinely be empty in the environment: read the server's query to
  learn the semantic condition that marks a row as unmatched, rather than
  guessing. Inserted timestamps must carry explicit UTC; verify by reading the
  column back.
- **Prove a filter parameter with two values.** One value returning rows does not
  prove the parameter is read — ignoring it returns the same rows. Compare two
  different values of the same parameter and require the results to differ.
- **A limit expectation is `min(limit, real count)`**, not the limit.
- **Compare against the baseline, not a second read-back.** Two post-operation
  reads are equal even when the operation was wrong.
- **`intent` must match the request**, preconditions must come from an
  independent source (not the response under test), and cleanup must be verified
  by reading back.
- **Fixed-value snapshots** need a documented provenance, a stable source
  revision, and a rule for what invalidates them.
- **Verify computed values in layers**: first prove the formula on the smallest
  input, then the endpoint wiring, then the aggregate — do not rewrite the
  product to make the number match.
- **Read the failure's attribution** before changing the case: probe input shape,
  a value copied from the document, and a real defect are three different fixes.

## MVP boundary

- Generate functional API automation with strict contracts, capture, cleanup,
  and provenance-aware assertions.
- Do not generate load tests merely because a response-time assertion exists.
- Treat Locust/performance suites as a separately selected extension.
- Do not copy product-specific authentication, endpoints, tenants, or cleanup
  rules from a reference implementation into Core or this Skill.
