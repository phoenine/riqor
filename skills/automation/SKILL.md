---
name: automation
description: Classify, plan, generate, and validate API, Web, and hybrid test automation using repositories declared by the active Project Profile. Use test-execution for confirmed runner execution and evidence normalization.
---

# automation

Use this skill after requirements, risks, test points, or test cases establish
the intended coverage. The Project Profile selects repositories, frameworks,
tracks, branches, and environment policy; this skill does not assume any
product or framework.

## Required context

- Current route and blockers from `agent-next explain`; do not reopen router
  documents or the full Stage Gate audit guide.
- If no routed Run exists, return to `agent-next` to create one.
- Project Profile repository entries with the required automation capability.
- Existing manual and automated coverage.
- Target environment and its confirmation policy.

Read [references/classification-rules.md](references/classification-rules.md)
when classifying test cases or reviewing an existing classification. Read
[references/api-suite-run-and-repair.md](references/api-suite-run-and-repair.md)
when a driven API suite fails and needs triage or repair, and
[references/assertion-parity.md](references/assertion-parity.md) when YAML and
framework assertion sets must stay aligned, and
[references/upload-endpoint-coverage.md](references/upload-endpoint-coverage.md)
when the endpoint consumes `multipart/form-data` and needs API cases.

## Workflow

1. Classify each case by automation level and target using its core oracle. Do
   not infer the target from setup steps or from the existence of a UI. When the
   oracle is a value the user sees, confirm which tier produces it before picking
   a target: a number the client computes and formats cannot become an `api`
   case, because the API test would assert only the inputs.
2. Inventory existing coverage in **every** automation repository the Project
   Profile declares before generating anything; a mature suite for the same
   endpoint means the work is only the delta. Then prove the supporting
   capability exists — client or Page Object signature, cited `path:line`, and
   the Profile's `tracks` — before writing `A0`. A transport the client cannot
   send (multipart upload) makes the family `A1` with one named hook, not `A0`.
   Prefer an existing matching case before generating new automation.
3. Resolve the repository and command from the Project Profile or its selected
   project Skill. Do not infer branches, endpoints, credentials, or framework
   conventions.
4. Produce an `automation_classification` or execution plan before writing any
   case, changing an automation repository, or running against a shared
   environment. Classifying after the fact means the inventory was skipped and
   the classification only rationalises decisions.
5. For eligible `A0/A1` API, Web, or hybrid rows, run the explicit scaffold
   command; it resolves the repository and implementation provider from the
   Project Profile:

   ```bash
   agent-next prepare-automation \
     --project <profile> --run-id <run-id> \
     --classification-artifact <AUTOCLASS-id> \
     --test-cases-artifact <TC-id> \
     --implementation-artifact <AUTO-id> \
     [--repository-id <id>] [--automation-target api|web] [--no-install]
   ```

   Treat this explicit command as authorization for the declared local scaffold
   only.
6. Request confirmation immediately before remote repository mutation.
7. Record implementation files, revision, validation, and remaining blockers in
   Run State and the relevant artifact. Hand executable selectors and commands
   to `test-execution`; do not interpret runner results here.

When API coverage needs a new YAML-driven pytest implementation and the Project
Profile selects `rigorpath-api-test`, load `pytest-yaml-api`. It owns bootstrap,
case generation, strict validation, and the `automation_implementation` record;
this generic Skill continues to own classification and confirmation boundaries.

When Web coverage needs a Playwright pytest implementation and the Project
Profile selects `rigorpath_web_test`, load `pytest-playwright-web`. It owns Web
case generation, project Page/Component Object reuse, failure-evidence wiring,
and implementation validation; this generic Skill continues to own
classification and confirmation boundaries.

## Standing rules

- **Assertions must not be looser than the case.** Every 预期结果 row needs an
  assertion that can fail. Asserting only the status code, widening the expected
  set, or dropping the control group turns the case into a smoke test while the
  report still reads green. Tightening is a review pass: first run the suite to
  learn the behaviour, then walk the case row by row and close the gaps. New reds
  after tightening get classified (wrong probe input / copied-from-doc value /
  real defect) instead of being reverted to go green — see
  [references/assertion-parity.md](references/assertion-parity.md).
- **Derive expected baselines from the source document, not from reading the API
  back.** When the acceptance criteria live in a template file (page-tab row
  counts, original field values, columns that are not persisted), reduce it plus
  the mapping rules to a generated fixture committed with the cases. Never store
  a read-back value as the expectation: any implementation would then pass, and
  the first run freezes the defect as the baseline.
- **Approval distinguishes "reserved" from "landed".** A sentence that mentions
  both automation and manual execution is a scope description, not a go-ahead:
  produce the classification only, then ask whether to write it or keep it
  reserved. Before writing cases or installing dependencies for them, get an
  explicit answer — writing code is the most expensive and most easily
  invalidated step.
- **Withdrawal after a reversal touches four places.** Removing the new cases,
  fixtures, and generated scripts (plus dependencies installed for them);
  deleting the `automation_implementation` and unregistering it from
  `state.artifacts` (back the state up first, and say the edit is a correction,
  not progress); rewriting the classification as manual-only (`N0`,
  `not_recommended`) while keeping it as the record of why; and clearing every
  `AUTO-###` reference that the deleted implementation used to define. Re-run
  `validate_artifact.py`, `traceability_lint.py`, and the gate afterwards.
- **A supplementary round is append-only.** Cases added after the implementation
  record passed its gate get their own round (new receipt, new record) rather
  than editing the passed artifact.

## Project extensions

Load a project-specific automation Skill only when the Project Profile selects
one. It may provide framework commands, repository layout, branch mapping, or
data-preparation rules, but it must preserve the confirmation and evidence
boundaries above.

## Do not

- Do not create a new automation framework when a declared repository already
  provides one.
- Do not guess API routes from source names; verify the real client or network
  path.
- Do not execute runners; use `test-execution` after implementation validation.
- Do not mutate shared state without explicit confirmation.
- Do not upload cases to a test-management system; use its selected sync Skill.
