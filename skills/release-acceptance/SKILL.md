---
name: release-acceptance
description: Release acceptance and version validation skill for agent-next. Use when locking release baselines, collecting release scope, defining acceptance plans, thresholds, blockers, execution evidence, release decisions, or post-release observation.
---

# release-acceptance

Use this skill for release acceptance workflows and release-readiness decisions.

## Required Reading

- Use the route and blockers already returned by `agent-next explain`; do not
  reopen the workflow index, selected README, or full Stage Gate audit guide.
- If no routed Run exists, return to `agent-next` to create one.
- `references/acceptance-pages-cases.md` when designing acceptance pages,
  acceptance cases, SPA validation units, or pages/cases synchronization.
- `references/version-source-sync.md` when release acceptance depends on local
  repository checkout, release tags, source refresh, or regenerated assets.
- `references/acceptance-asset-checks.md` before checking or reporting
  pages/cases consistency, source evidence, or acceptance asset quality.
- `references/deployment-artifact-checks.md` when the promise is "it installs
  on the customer's network": image lists, chart rendering, tag traceability.
- `references/gated-feature-verification.md` when a feature only activates
  behind a license, key, or flag: the three evidence layers it needs.
- `references/finding-reverification.md` when re-verifying findings on a named
  environment, item by item.
- Relevant release knowledge under `knowledge/`

## Finding re-verification (standing rules)

- Every verdict carries environment + transport + version; a finding verified on
  one transport is not verified on the other.
- Close findings with evidence that they do not hold, do not apply to this
  deployment, or have been resolved on the tested version. Keep "not reproduced",
  "not triggered", and "unproven" visible as pending verification with the
  missing conditions. Assign confirmed, unfixed findings a disposition such as
  open item, tech debt, watch item, or deployment check.
- Something that only occurs when data is constructed is "not reproduced (needs
  construction)"; if you cannot construct it, say "unproven" — never substitute an
  inference for a measurement.
- External trackers get drafts only: do not create or comment on tickets
  automatically, and submit after the user confirms.
- Recipes, injection shapes, and write-back locations:
  `references/finding-reverification.md`.

## Verifying the deployed state

- "Which version is actually deployed" is not answered by the deployment's image
  tag: tags get reused and re-pushed, so the declared tag and the running code can
  disagree. Evidence order: the pod's imageID → the registry's newest manifest by
  `created` → the md5 of image-layer files against the same path inside the
  container.
- Compare content md5, not commit ids: the same change is often committed once per
  branch (same content, different parents, minutes apart). "The tag is not on this
  branch" does not mean the version is wrong.
- When tag and content contradict each other (tag NOT_FOUND while the pod runs, or
  the tag maps to commit A while the container matches commit B), record
  "deployment version identifier is untrustworthy" for operations and take the
  container content as the acceptance baseline.
- If an upgrade turns runtime-created tables into "the table must already exist",
  confirm each table exists **and has data**; verify with the next scheduling round
  rather than waiting for a data change, and record the old tag as the rollback
  point.
- Commands and the reading table: `references/version-source-sync.md`.

## Inputs

- Release version, tag, branch, or environment.
- Release type and candidate/freeze status.
- Project-defined release scope tracks for the release bundle.
- Current-version features, bug fixes, release notes, MRs, or commit range.
- Automation and manual test inventory.
- Environment, account, and data scope.

## Outputs

- Release baseline record.
- Scope source completeness and out-of-scope rationale.
- Scope Gap between declared scope, tag diff, deployment/configuration changes,
  and project-selected issue or test-management items.
- Acceptance plan, thresholds, and blockers.
- Acceptance execution evidence.
- Release decision.
- Post-release observation record when in scope.

## Artifact Workflow

Create release-level acceptance deliverables with `tools/copy_template.py`
under the Project Profile artifact root. Keep feature, bug, test point, test
case, and automation assets under their owning scope and track; release
artifacts reference those assets instead of copying them.

```bash
python -m tools.copy_template \
  --run-id <run-id> \
  --template acceptance-plan \
  --producer-phase "Acceptance Plan" \
  --artifact-id ACC-PLAN-001 \
  --destination <artifact-root>/releases/<release>/acceptance-plan.md
```

```bash
python -m tools.validate_artifact \
  --artifact-file <artifact-root>/releases/<release>/acceptance-plan.md \
  --artifact-type acceptance_plan \
  --artifact-id ACC-PLAN-001
```

Supplement test cases with `--template test-cases` and
`validate_test_cases.py` (see `test-case-design`). Supplement cases belong under
the owning scope, not inside the release bundle directory.

## Test-management closure

Creating or updating an external acceptance order is optional and requires the
Project Profile-selected integration Skill, environment checks, and explicit
confirmation. Link the external order to existing test cases where possible,
then record returned order/case IDs in traceability and execution evidence.

## Project-specific checks

Load a Project Profile Skill when a project requires generated acceptance
pages, repository refresh, or a dedicated asset checker. Do not assume that a
project-specific checker exists in the generic repository.

## Do Not

- Do not run automation; use `automation`.
- Do not decide release acceptance before execution evidence and issue
  classification exist.
- Do not accept production-environment release readiness without rollback or
  recovery readiness when required.
- Do not update an external test-management platform without its selected
  integration Skill and confirmation.
- Do not duplicate track-owned test cases into the release bundle; reference
  the owning scope and track assets instead.
