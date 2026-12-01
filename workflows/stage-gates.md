# Stage Gates

Stage gates define the minimum evidence required before a workflow phase can be
presented as complete or allowed to continue. Gates are fail-closed: missing
state, missing evidence, missing skill records, or missing confirmation blocks
the next phase.

This is a human audit guide, not required per-phase Agent context. Agents use
`agent-next explain --run-id <run-id>` for current blockers and `agent-next
gate --project <profile> --run-id <run-id>` for enforcement. The Workflow
manifest and `tools/stage_gate.py` remain authoritative.

## Machine Enforcement

Phase-specific machine rules live in each `workflows/<id>/workflow.yaml`.
`tools/stage_gate.py` loads those declarations and checks whether the gate
passes. When prose and machine rules differ, the Workflow manifest wins.

Run the gate before presenting a phase as complete:

```bash
python -m tools.stage_gate --state outputs/<project>/runs/<run-id>/state.json
```

The repository root is the ancestor of that file which contains `tools/` and
`workflows/`. `--root <repo>` overrides the inference. `--entry` and `--phase`
must already match the run; they do not move it.

Use `--global-only` to run only cross-phase checks. By default, the tool also
applies the phase rule for the current `entry` + `phase`.

Every phase also inherits [Global Gates](#global-gates) (router skill, skill
receipts, confirmations, and so on). The table below lists **phase-specific**
machine rules only.

The global gate runs `tools/traceability_lint.py` against current Run artifacts.
Duplicate definitions, dangling `REQ/RISK/TP/TC/AUTO/BR/Q/SRC` references, and undefined
`RA` references fail closed.

### Machine Rules By Phase

The authoritative declarations are the `phases[].gate` entries in each
`workflows/<id>/workflow.yaml`. The selected Capability contributes its own
implementation Skill when a run is prepared.

Inspect the active Workflow manifest instead of maintaining a second copy of
its rules in this document. `agent-next doctor --project <profile>` validates
the manifest, phase documents, Capabilities, Skills, and artifact templates as
one registry.

Skip optional phases with `optional_skip:<phase>: <reason>` in `notes[]`.

Some phases also require note prefixes in `notes[]` — for example
Machine: `intake_input:` on feature-quality Intake; `bug_intake:` /
`bug_surface:` on bug-regression Bug Intake; `decision_path:` on Decision Gate.

### Note Prefixes

Evidence not yet modeled as structured fields can be recorded in `notes[]`:

| Prefix | Use |
|---|---|
| `intake_input:` | Feature-testing intake source |
| `bug_intake:` | Bug-regression intake source |
| `bug_surface:` | Bug risk/coverage classification; output routing comes from Project Profile artifact root, scope, and owning track |
| `knowledge_not_applicable:` | Phase read no knowledge files |
| `repository_not_applicable:` | Phase inspected no repositories |
| `decision_path:` | Bug-regression decision gate selection |
| `regression_strategy:` | Bug-regression execution strategy |
| `data_injection:` | Project-selected test-data preparation evidence |
| `external_sync:` | Result from a Project Profile-selected test-management integration Skill |
| `case_design_receipt:` | Confirms `test-case-design-methodology.md` was read before writing test cases |
| `coverage_review_receipt:` | Confirms `coverage-review-rules.md` was read before finalizing test cases or coverage match |
| `case_rules_receipt:` | Confirms `case-writing-rules.md` was read before writing test cases |
| `release_baseline:` | Release version/environment lock record |
| `release_scope:` | Release scope collection summary |
| `scope_gap:` | Release scope mismatch between declared scope, tag diff, deployment/config, migration, or external records |
| `automation_execution_plan:` | Release acceptance API/Web automation routing and planned/confirmed commands |
| `automation_execution_skip:` | Explicit reason a release automation target cannot be executed |
| `execution_evidence:` | Acceptance or regression execution evidence |
| `external_acceptance_order:` | External test-management acceptance order and linked existing test cases |
| `release_decision:` | Final release decision record |
| `optional_skip:<phase>:` | Optional phase intentionally skipped |

## Global Gates

Every phase must satisfy these checks:

| Check | Required Evidence |
|---|---|
| Run state exists | `outputs/<project>/runs/<run-id>/state.json` or equivalent durable state. |
| Run state version current | `schema_version` matches the current schema contract. Legacy states require explicit migration. |
| Project and owning tracks selected | Runs record `project_id` and one or more Project Profile `tracks`. |
| Release scope tracks selected | Release-acceptance baseline and scope phases record one or more Project Profile `release_scope_tracks`. |
| Workflow selected | `entry`, `workflow`, and `phase` are recorded. |
| Skills declared | `required_skills` includes the router skill and all phase-specific skills. |
| Skills loaded | `skill_receipts` contains every required skill for the current phase; its repo-relative path exists and its sha256 matches the current file. |
| Knowledge used | Relevant `knowledge/` files or required skill references used by conclusions are listed in `knowledge_used`, their repo-relative paths exist, or the phase records a `knowledge_not_applicable:` note in `notes[]`. |
| Repository evidence | Required repositories include path, revision, and files or commits actually inspected, or the phase records a `repository_not_applicable:` note when no repo was read. |
| Environment checked | Required `.env` groups are checked before remote reads or execution. |
| Artifacts tracked | Generated artifacts are listed with path and producing phase. |
| Traceability valid | Internal `REQ/RISK/TP/TC/AUTO/BR/Q/SRC` endpoints resolve in current Run artifacts; duplicate, dangling, and undefined `RA` references fail. |
| Confirmations tracked | Required user confirmations are recorded before side-effect actions. |

## Global Blocking Actions

These actions must never run before explicit user confirmation:

- External test-management create, update, delete, upload, or status change.
- test-management acceptance order create/update or case association changes.
- Bug create, close, reopen, or assignment change.
- Test data mutation in shared environments.
- Automation execution against shared or production-like environments.
- SSH access to test servers.
- Deployment, image, chart, or environment replacement.
- Shared knowledge update.
- Shared repository configuration update.

## Artifact Rules

- If a template exists for an artifact type, the artifact must be created from
  that template via `tools/copy_template.py`. Hand-written Markdown without
  Required body sections fail `stage_gate.py`.
- `tools/stage_gate.py` validates every registered artifact file:
  - `test_cases` → `validate_test_cases.py` (template sections,
    `TC-00N` headings, test-case design / coverage review / case-writing
    receipts)
  - all other templated types → `validate_artifact.py` (template sections,
    `artifact_type`, template section markers)
- Every generated artifact must record minimal metadata: `id`, `type`,
  `producer_phase`, `source_artifacts`, `evidence`, and `validation`.
- `validation` in Run State is a projection of the artifact manifest
  (`outputs/<project>/runs/<run>/artifacts/<id>.json`): a passing phase gate sets the phase's
  artifacts to `passed` and mirrors that into the manifest. The gate compares the
  two and fails on a mismatch instead of trusting either copy. Validation and
  publication stay separate: a passing gate never sets `status: ready`, so a
  draft is not selectable by Inventory until `gate --mark-ready` publishes it.
- A phase can complete without an artifact only when the workflow explicitly
  marks the artifact as not required and explains why.

## Traceability Rules

- Every artifact must reference its upstream artifact IDs.
- The expected chain is:
  `Requirement -> Risk -> Test Point -> Test Case -> Automation -> Execution -> Bug -> Report`.
- Optional steps may be absent, but the report must still show the chain that
  exists.

## Knowledge Rules

- Requirement, risk, test point, test case, acceptance, and report phases must
  read relevant knowledge first.
- Knowledge is reusable context, not source evidence.
- Gates check `knowledge_used`, not only `knowledge_read`.
- Proposed knowledge updates must be stored as proposals until the user confirms
  the change.
- A phase that reads no knowledge must record a `knowledge_not_applicable:`
  note in `notes[]`.
- **AI-first routing**: navigate from the Project Profile knowledge index and
  each page's `related[].path`; do not rely on wikilinks or guessed filenames.
- `knowledge_used[].path` must match an actually opened file under
  `knowledge/`.

## Repository Rules

- Source analysis phases prefer Project Profile product repositories over
  remote inspection.
- Automation phases use Project Profile automation repositories.
- Data setup phases use Project Profile tool repositories.
- Each repository record must include path and one of branch, tag, commit, or
  explicit local working tree state.
- Repository evidence must list files, commits, or other concrete references
  inspected for the phase.

## Fail-Closed Rules

Fail the gate when any of these are true:

- Required skill was not loaded.
- A required skill receipt belongs to another phase, points to a missing file, or its sha256 is stale.
- `workflow` does not match the selected `entry`.
- The immediately preceding phase has no passed gate result.
- Repository evidence names no matching repository record, or that record has no revision/working-tree state.
- Required repository revision is missing.
- Required knowledge use is missing and no `knowledge_not_applicable:` note is recorded in `notes[]`.
- Required `.env` group is missing.
- Artifact path is missing for a required artifact.
- Source evidence is required but absent.
- Side-effect action lacks explicit confirmation.
- A phase attempts to skip its declared predecessor without recorded rationale.
- The workflow entrypoint changes mid-run without updating run state.
