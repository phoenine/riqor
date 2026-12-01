---
name: requirement-analysis
description: Read PRDs, requirement sources, feature descriptions, bug context, release inputs, and repository evidence to produce testable requirement specifications and intake summaries.
---

# requirement-analysis

Use this skill for requirement and context intake. Keep it focused on source
understanding and requirement specification; route test design to other skills.

## Phase Context

Use the route and blockers already returned by `agent-next explain`; do not
reopen the workflow index, selected README, or full Stage Gate audit guide.
If no routed Run exists, return to `agent-next` to create one instead of
reconstructing routing context here.

Read only what the current task needs:

- For Feature Intake, Bug Intake, or release source collection, read
  [references/intake-sources.md](references/intake-sources.md) only when the
  input comes from external or mixed sources.
- For Requirement Specification, read
  [references/requirement-specification.md](references/requirement-specification.md)
  and `templates/artifacts/requirement-spec.md.tmpl`.
- Read
  [references/multi-source-change-analysis.md](references/multi-source-change-analysis.md)
  only when the scope spans multiple sources or repositories.
- Read [references/knowledge-proposals.md](references/knowledge-proposals.md)
  only when stable reusable knowledge is missing or changed.
- Read only relevant Project Profile knowledge pages.

## Responsibilities

- Separate normative source facts, implementation evidence, test-design
  derivations, and assumptions.
- Produce the current phase's intake summary or requirement specification, open
  questions, and source or repository-evidence log.
- Preserve stable Atomic Requirement IDs and exact source locations.
- Route risks and test design to their owning Skills.

## Boundaries

- Do not invent missing business rules or treat knowledge as current-task
  source evidence.
- Do not write test points or test cases.
- For new knowledge pages, record structured proposals and persist them with

  ```bash
  agent-next knowledge --project <profile> --run-id <run-id> \
    --source-artifact REQ-<id>@<revision> --confirm [--confirmed-by <name>]
  ```

  after the source requirement passes its gate and the user approves the listed
  changes. Reuse any approval that
  already covers those changes. Existing pages require a separate content
  review. Follow `references/knowledge-proposals.md`.

## Pitfalls

- **Template conformance is gate-enforced.** A specification written in free form
  (`**说明**` instead of `**需求陈述**`, a missing marker section) fails its phase
  gate even though the file exists. Normalize in place, preserving content, ids,
  and sources; verify with
  `python -m tools.validate_artifact --artifact-file <f> --artifact-type requirement_spec`.
- **The `依据` field has three slots, and `待证假设` is a type, not a status.**
  Format: `basis-type · conclusion-status · source`. The type slot accepts only
  `明确来源` / `用户确认` / `待证假设`; inventing a type such as `用户裁决` fails with
  `REQ-0NN: 依据类型 must be one of`. A decision is recorded as `用户确认` + status
  已确认 + the date and outcome in the source slot. The status slot accepts only
  已确认 / 待确认 / 存在冲突. The validator reports the first offender only — re-run
  it after fixing each one.
- **A PRD's acceptance criteria usually outnumber the ticket's description.** The
  ticket description lists the subset committed for this release. Diff the PRD's
  numbered items against it during Intake: extra items stay as requirements and
  are declared in scope, missing items become open items. Never narrow the scope
  to the ticket description on your own — narrowing is the user's decision.
- **A control existing does not mean the capability is implemented.** A frontend
  constant or dropdown option can be grepped while only being a placeholder:
  follow it to the consuming point (which state is read, whether it reaches the
  request or a local calculation). Self-descriptions like "only a UI choice, not
  used in calculation" become open items immediately. The variant to watch for is
  dead code: a commented-out render block leaves the constant, the `useState`, and
  the exported label in place, so the build passes and grep hits. Verify in order:
  grep the `aria-label` or option constant inside the view, confirm the hit is a
  render site rather than a definition, then confirm the block is not wrapped in
  a JSX comment. Only then can you claim "control exists but has no effect".
- **A consumed gating constant does not mean the gate works.** Seeing `isProVersion`
  consumed by `locked-tab` / `setShowUpgradeModal` and concluding "no gating" is
  wrong. Check the `useState` initial value and where its setter is called: zero
  calls means the value is frozen at its default, so the conclusion is "the
  decision is not wired", not "gating is absent" — the two imply different fixes
  and different impact columns.
- **A screenshot attached to the requirement is often the only definition of a
  boundary clause.** One sentence in the body ("when X does not match, do not show
  Y") usually lacks the判定 basis, the display shape, and the boundary example —
  all three live in the image. Record which image proves what, one `SRC-###` per
  image, and only raise an open question when neither image nor body answers it.
  Fetching attachments and verifying their bytes is
  `zentao-sync`'s attachment section. A list inside a cropped screenshot is not
  the full exclusion set: align each item with the implementation's enum and
  exclude only the ones that genuinely do not exist.
- **A template or import file shipped with the PRD is part of the requirement.**
  Download it, fetch the same resource from the implementation repository (raw
  file API at the running revision), and compare sha256 first — a match proves the
  implementation uses the PRD's template, which is stronger than row-by-row
  reading. Then compare sheet names, row counts, and boundary rows. Take row
  counts from the template itself, never from a test assertion; read the template's
  header notes, which decide which rows are not data. Dirty values in the template
  (duplicate codes, case-mixed enums, values that violate NOT NULL) are template
  data problems: record them as open items for the user to rule on, not as
  implementation defects.
