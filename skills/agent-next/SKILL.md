---
name: agent-next
description: Lightweight router for agent-next workflows. Use when any task involves agent-next feature testing, bug regression, release acceptance, workflow routing, run state, stage gates, local repositories, knowledge, or routing to project-selected downstream skills.
---

# agent-next

Mandatory router for `agent-next`. Declares downstream skills; does not write
test assets.

## Context Loading

Repo root = package root. Keep one copy of routing context in the conversation:

1. For a new run, read `workflows/index.md` to pick the entry, then
   `references/artifact-routing-and-migration.md` for the canonical artifact path
   shape. A workflow README's Deliverable Routing table is only a cross-check,
   never the source of truth — it may still show the old
   `{root}<type>/<feature>-...` layout.
2. Create or update Run State, then use `agent-next explain --run-id <run-id>`
   for the current route, phase document, required Skills, artifacts, and blockers.
3. Read only the returned current phase document.
4. Use `agent-next gate --project <profile> --run-id <run-id>` for enforcement.
   Do not load `workflows/stage-gates.md` unless the user asks for a Gate audit.

```bash
python -m tools.phase_doc --entry <entry> --phase "<phase>"
```

Do not reopen the index or workflow README after Run State exists, and do not
read every `phases/*.md` file in one turn.

If no entrypoint applies, ask one short clarification before run state or artifacts.

## Required Reading

Read only when the current task needs it:

- `references/repository-sync.md` — select and record only the source repositories needed by the current run.
- `references/artifact-gate-mechanics.md` — what the stage gate actually checks
  and why a phase passes.
- `references/artifact-routing-and-migration.md` — where artifacts live and how
  layout migrations are performed.
- `references/defect-analysis-doc.md` — defect analysis document shape.
- `references/deployed-baseline-verification.md` — verifying a deployed baseline
  before attributing a defect.
- `references/environment-files.md` — the project and shared `.env` layers, their
  precedence, and migration.
- `references/extending-workflows.md` — adding a workflow, phase, or capability.
- `references/focused-commit-isolation.md` — separating concurrent edits into
  focused commits.
- `references/run-state-recovery.md` — repairing or resuming a broken run.

## Start from the environment

Use the environment summary when the current task needs a forge, tracker, or document platform:

1. `python -m tools.agent_next env --project <project> --advise` — one line per declared group:
   `READY`/`PARTIAL`/`MISSING`, the CLI that serves it, the repository skill
   that covers it, and the keys still missing. Values are never printed.
2. `python -m tools.agent_next env --declared` — the raw key inventory from
   `.env.example`, with `SET`/`EMPTY`; use it when you need to explain a gap.
3. Tell the user what is ready and what is not (e.g. "GitLab 4/4 → repositories
   can clone; Zentao 3/4 → product id missing"). If several sources are ready,
   ask which one this task should use; never substitute another host on your
   own.
4. Only then act, with the tool the group names: `repositories` for repository
   checkout, the `zentao` CLI (skill `zentao-sync`) for tasks/stories/bugs,
   `lark-cli` (skills `lark-doc`/`lark-im`) for documents and messages.

A missing group blocks the integration that needs it. Resolve repository URLs
from evidence for the current task and use the repository sync reference when
source code is needed.

## Routing

Choose exactly one entrypoint per `workflows/index.md`. Pass its bare id (for
example `feature-quality`) to `run --workflow`; the entry directory is
`workflows/<id>/`. `state.workflow` then records that entry's README path,
`workflows/<id>/README.md` — `gate` rejects any other value. Load only
phase-required skills from the skill index.

## Responsibilities

- Create or update run state under `outputs/<project>/runs/<run-id>/` with `tools/run_state.py`.
- Record `project_id`, `tracks`, `entry`, `workflow`, `phase`, `required_skills`,
  `loaded_skills`, and a `skill_receipts[]` entry per loaded skill.
- Declare repositories, knowledge, and environment groups for the current phase.
- Stop when `stage_gate.py` fails.

## Do Not

- Do not write requirement, test point, test case, acceptance, or report assets.
- Do not write external platforms, run automation, or mutate shared data, environments,
  repositories, or knowledge.
- Do not read the full workflow monolith or every `phases/*.md` in one turn.
- Do not navigate knowledge by wikilinks or filename guessing; use
  `related[].path`.

## Knowledge Loading

Start at the knowledge index declared by the Project Profile. For
operations, follow the profile-selected index. Follow `related[].path`. Record opened paths in `knowledge_used`.

## Confirmation Gates

Require explicit user confirmation immediately before remote writes, shared
environment execution, shared data or knowledge mutation, SSH, or deployment.

## Pitfalls

- **Bug Intake has no artifact** — only `notes[]` (`bug_intake:`, `bug_surface:`,
  etc.). Routing: `references/artifact-routing-and-migration.md`.
- **No skip-ahead** — complete upstream phases before Execution or case-writing.
- **Read downstream references** before writing artifacts (e.g. `test-case-design`
  → `references/test-case-design-methodology.md`,
  `references/coverage-review-rules.md`, and
  `references/case-writing-rules.md`).
- **No remote repo mutation without confirmation** — no GitLab MR merge, force-push,
  branch checkout, or push in Project Profile repositories.
- **Skill updates** — when this repository's `skills/` change, sync it into the
  agent's profile (e.g. `~/.hermes/profiles/<name>/skills`), re-read the
  workflow, and reset to Phase 1.
- **API verification** — confirm the selected track; trace real API path from user curl or
  browser network tab; reuse cookies — do not guess endpoints.
- **Verify the deployed baseline with read-only evidence** such as the active
  image digest, file metadata, or symlink target. If an experiment requires a
  shared-environment change, prefer an isolated environment. Before any direct
  or delegated change on a shared target, get explicit confirmation for the
  target, impact, and restoration steps together. Record the read-back after
  the authorized restoration.
- **External document platforms are not login walls** — a doc/wiki link as requirement
  source means: check the platform CLI first (`command -v <cli>`, auth status) and read
  through it during Intake. An unset `.env` group only says the process environment is
  empty, not that the source is unreadable. Fetch images and synced blocks together with
  the body; boundary clauses often live only there.
- **One run per batch, a fresh run for a later single ticket** — a batch handed over at
  once gets one run with one `bug_intake:` note per ticket (title, symptom, fixer, fix
  branch, commit) and a comma-separated `bug_surface:`. A ticket handed over later gets
  its own run whose intake note cites the batch run instead of re-reading the page.
- **Rebuild runs that predate Run State** — recreate from phase 1 and replay
  the gates in order. For each existing output, register its manifest with
  `agent-next register`, associate it with the current phase as pending, and
  validate it before publishing. Follow `references/run-state-recovery.md`.
- **The gate is stricter than the phase's own artifact list** — it requires the
  predecessor gate to have passed, re-validates every registered artifact against its
  template (a missing section or any `<...>` token blocks, and the placeholder scan
  covers quoted code: generics, shell redirection, HTML), and re-lints traceability: an
  id mentioned only in prose (`AUTO-###`, another run's `TC-0NN`) is a dangling
  reference, and an id defined twice is `duplicate_definition`. Run
  `python -m tools.traceability_lint --state outputs/<project>/runs/<id>/state.json` before `gate`.
