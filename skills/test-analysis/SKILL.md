---
name: test-analysis
description: Risk, impact, and test point design skill for agent-next. Use when creating feature risk analysis, bug impact analysis, release risk scope, coverage focus, risk matrices, test points, or requirement-to-risk traceability.
---

# test-analysis

Use this skill to turn requirements, code evidence, bug fixes, or release scope
into risks, impact areas, and test points.

Core boundary:

```text
test-analysis determines coverage.
test-case-design implements coverage.
test-case-design may detect gaps, but must not silently redefine coverage.
```

## Required Reading

- Use the route and blockers already returned by `agent-next explain`; do not
  reopen the workflow index, selected README, or full Stage Gate audit guide.
- If no routed Run exists, return to `agent-next` to create one.
- `references/test-analysis-methodology.md` when creating or revising test
  points, risk coverage, impact coverage, or requirement-to-test traceability.
- `references/performance-regression-verification.md` when the defect is a
  timeout, scan-volume, or latency regression: comparison basis, same-environment
  baseline, and the range the conclusion applies to.
- `references/test-point-examples.md` when the expected output shape or
  analysis depth is unclear.
- `references/source-code-verification.md` when risks, impacts, or test points
  depend on source behavior.
- `references/bug-regression-rules.md` when the workflow is bug regression or
  the task starts from a defect/fix.
- `references/file-import-and-encoding-probes.md` when the change touches file
  import or export: file shape x parser strictness x encoding probe matrix.
- `references/permission-risk.md` when the change touches users, roles,
  authorities, scopes, visibility, permissions, or access-controlled data.
- Relevant knowledge under `knowledge/`

## Inputs

- Confirmed requirement specification, bug intake, or release scope.
- Repository evidence from Project Profile product repositories.
- Existing defect, risk, or acceptance context.
- Knowledge-used log.

## Outputs

- Change scope document (`change_scope` via `change-scope` template).
- Impact / risk analysis (`risk_analysis` via `risk-analysis` template).
- Coverage match is owned by `test-case-design`; this skill supplies impact and
  regression risk inputs and may perform Coverage Scope Review.
- Test point document when the workflow phase requires it. Test points define
  coverage intent, not executable steps.
- Traceability from upstream requirement, bug, change, or release scope.

## Test Analysis Workflow

When producing test points or coverage focus:

1. Read `references/test-analysis-methodology.md`.
2. Select `analysis_depth: simple | standard | complex`.
3. Identify only applicable test dimensions.
4. Derive test conditions from requirements, bug facts, change scope, source
   evidence, and knowledge.
5. Select test design techniques at test point level when useful.
6. Produce test points as coverage classes / coverage intent.
7. Review Requirement / Risk / Condition / Test Point continuity.
8. Use a coverage matrix only when traceability is many-to-many or hard to
   verify directly.

Requirement coverage is evaluated against Atomic Requirement IDs inside the
Requirement Spec, not only against the `REQ-SPEC-*` artifact or an upstream
Feature ID. Map every Atomic Requirement to one or more Test Points or an
explicit Coverage Gap; never mark a coarse parent as covered when only some of
its rules are represented.

## Risk Analysis Contract

Use the risk matrix as a compact index and `## 风险详情` as the authoritative
content for each risk. Every `RISK-###` detail must record:

- Source, Primary Risk Type, optional Subtype, and optional Tags.
- Stable Status and Level.
- Problem Essence, Trigger Conditions, Impact, Doubts, and Validation Method.
- Code Evidence when a product repository was provided and the risk makes a
  source-backed claim. Cite repository, revision, path, symbol or line, and the
  supported conclusion. If no repository was provided, write `not_available`;
  never invent evidence.
- A separate Decision Note when a risk is accepted or dismissed. Do not embed
  lifecycle decisions inside the Status value.

Select exactly one Primary Risk Type from the stable taxonomy in
`references/test-analysis-methodology.md`. Use Subtype for the concrete failure
mode and Tags for cross-cutting conditions such as timing, concurrency,
permission, recovery, boundary, or regression. When several categories apply,
choose the type that best describes the failure's primary nature and retain the
others as Tags.

Risk Type selects candidate analysis dimensions and techniques; it does not
automatically create Test Points or Test Cases. Derive coverage from the risk's
reachable trigger, impact, doubts, and evidence.

For platform or shared-framework scope involving authentication, authorization,
sessions, tenant context, routing, shared configuration, or common client
infrastructure, explicitly assess `security`, `availability_resilience`,
`performance`, and `compatibility`. For each category, either link justified
Risk / Test Point IDs or record `not_applicable` with a scope-specific reason.
Assessment is mandatory; generating coverage remains conditional on reachable,
evidence-backed risk.

Do not invent performance thresholds, supported browsers, viewports, storage
modes, or failure-injection capabilities. Source concrete targets from the
Project Profile or authoritative project evidence. Without a normative target,
write a characterization objective, Risk, Coverage Gap, or Open Question rather
than a pass/fail requirement. Route concurrency, timeout, partial-failure, and
recovery checks to API, component, integration, or fault-injection surfaces when
manual UI execution cannot produce or observe them reliably.

When writing a `test_points` artifact, start from
`templates/artifacts/test-points.md.tmpl` and keep `analysis_depth` explicit.

Test point fields are intentionally conditional:

- Always include Source, Risk or Coverage Intent, and Priority.
- Include Dimension for Standard / Complex analysis.
- Include Condition when a condition space exists.
- Include Technique when using BVA, equivalence partitioning, decision table,
  state transition, scenario, combination, regression, or risk-based analysis.
- Include Evidence when claiming source-backed behavior.

## Failure-masking patterns to write as risks

When a change touches a write path, these patterns turn every backend failure
into an apparent success. Record each as a risk, not as a code-review remark:

- **Fire-and-forget endpoint**: the controller returns `void` or a bare 200 while
  the real work runs in an async, transactional worker, usually batched.
  Exceptions land in the async handler: one log line, no status, no metric. Each
  batch commits or rolls back on its own, so partial updates are normal and
  irreversible.
- **Optimistic patch on the client**: the UI writes the submitted value into its
  local model, then overlays it on freshly fetched data after a poll, reporting a
  write the server never made.
- **Divergent sibling paths for one action**: row-selected and select-all hit two
  implementations whose SQL differs by one clause — one converts a sentinel to
  NULL, the other writes the sentinel into a foreign key that has no such row.
  Diff the two paths; the second one is the risk.

## Risk review shape

Risks are adjudicated one at a time: one-line 现象 → 机制 with `file:line` →
实测 (this environment's numbers and how they were obtained) → 影响 → 判据 (what
"correct" would be) → 定级建议, then exactly one decision point offering 2-3
pickable dispositions. Do not dump the whole list at once, and do not append fix
lists to a per-risk pass that only asks for identification.

- When the user asks to run through every risk, batch it: measure all risks,
  write every disposition back in one pass, present one consolidated table
  (现象 / 机制 with file lines / 实测 / 判据 / 定级), and collect remaining decisions
  at the end. One turn per risk after such a request reads as stalling.
- Grading may come after measurement, but write-back must be immediate: with
  "execute first, grade later", every risk still ends the pass with an
  evidence-derived status and a decision note holding the numbers; only the level
  stays open, and the report says which levels are pending.
- A mechanism is a hypothesis until a measurement decomposes it. When evidence
  splits cost into queries × per-query cost, write the corrected mechanism back;
  a plausible claim from impact analysis can be wrong by an order of magnitude.
- A scope premise written into a risk ("the existing objects are empty", "the
  field is not implemented") must be measured (counts per group plus a difference
  set against the template) before the impact column is written.

## Adjudicated decisions delete the risk

Once the user confirms a scope decision (a definition, a threshold, "exclude
today"), that risk's uncertainty is gone: delete the whole `RISK-###` — do not
downgrade it to `accepted` and do not leave it in the pending list. The boundary
is residual impact, not the act of deciding: if a user-visible cost survives the
decision (manual recovery, a prompt that contradicts expectations), keep the risk
and rewrite it as a usability risk with its essence and decision note corrected.

Deletion must cascade through every reference, or the lint reports dangling
links: the detail section, the matrix row, the traceability row, the per-requirement
risk column (`none` plus one line), the "risks converge to N" sentence, the
downstream test-points risk column and coverage table, and every case whose
`断言依据` says `risk_derived | RISK-###` (rewrite to `requirement | REQ-###` and
turn the either/or expectation into the decided assertion). `validate_artifact.py`
passes on the leftovers; only `traceability_lint.py` catches them. Also remove
the decided rows from the pending-question table and every `（见 Q-00x）` pointer.

When the user says "confirm it yourself", decide it from the implementation
contract, the PRD acceptance criteria, or observed code behaviour, and record the
basis and its effect on case expectations. Only genuinely product-level choices
(priority, which definition to adopt, accepting a recovery cost) stay open.

## Grading a gap needs a baseline

Before calling a completeness gap a defect introduced by the change (missing i18n
key across locales, missing column in an export, missing marker in a template),
compute per-target completeness against the reference target. If the other
targets were already far behind, the new gap is not a new deviation: dismiss it
and mention it as a release note. When an earlier judgment flips, name the
evidence that overturned it — silent reversals get challenged.

## Review rounds answer "does it still hold"

When asked whether the risks still exist, answer per risk with current state
(still there / resolved / reclassified, which evidence overturned it, current
level), not by restating the previous text. Measure once per risk with a
repeatable probe against the target environment before deciding the state.

## Traceability Lint

Test Points are the coverage authority. Before presenting Risk Analysis or Test
Design as complete, run the Run-scoped lint after artifact validation:

```bash
python -m tools.traceability_lint --state outputs/<project>/runs/<run-id>/state.json
```

The lint must resolve internal `REQ`, `RISK`, `TP`, `TC`, `BR`, and `Q`
references against definitions in the current Run artifacts. Duplicate
definitions and dangling references are errors; do not complete the phase or
silently replace a missing ID. A likely nearby ID may be reported as a hint only.

`RA-###` is not supported until the repository defines what RA represents and
where it is declared. Treat an RA reference as an error instead of guessing its
meaning. External platform identifiers such as Bug or task IDs remain evidence
references and are not required to have local Markdown definitions.

## Bug Regression Deliverables

Record `bug_surface:` in Bug Intake, then write Markdown below the active
Project Profile `artifacts.root` and scope. Use the owning track recorded in Run
State; never route from a product name embedded in this Skill.

```bash
python -m tools.copy_template \
  --run-id <run-id> \
  --template change-scope \
  --producer-phase "Change Scope" \
  --artifact-id CHANGE-SCOPE-001 \
  --destination outputs/<project>/bugs/<bug>/change-scope.md
```

```bash
python -m tools.copy_template \
  --run-id <run-id> \
  --template risk-analysis \
  --producer-phase "Impact Analysis" \
  --artifact-id IMPACT-001 \
  --destination outputs/<project>/bugs/<bug>/risk-analysis.md
```

## Do Not

- Do not create detailed test steps; use `test-case-design`.
- Do not encode individual concrete values as separate test points unless they
  represent distinct business risks; concrete values belong to test cases.
- Do not write deliverable Markdown under `runs/`; `runs/` is for state only.
- Do not claim source-backed risk without repository evidence.
- Do not use multiple Primary Risk Types to avoid choosing the risk's main
  failure domain; use Subtype and Tags for secondary characteristics.
- Do not generate a fixed suite of tests from Risk Type alone.
- Do not complete Risk Analysis or Test Design while Traceability Lint reports
  duplicate, dangling, or unsupported internal references.
- Do not design only happy paths.
- Do not skip impact analysis for bug regression when change scope is available.
