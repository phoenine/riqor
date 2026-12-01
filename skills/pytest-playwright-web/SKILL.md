---
name: pytest-playwright-web
description: Generate and validate traceable project-level Playwright pytest automation using the rigorpath_web_test runtime. Use when Web test points or cases should become executable browser automation and the active Project Profile selects this Skill or runtime.
---

# pytest-playwright-web

Use this implementation Skill only after `automation` classifies coverage as
Web automation and the active Project Profile selects this Skill or explicitly
selects the `rigorpath_web_test` runtime.

## Required inputs

- Verified user flow and observable UI evidence. Never invent selectors or
  navigation paths from requirement wording alone.
- `test_points` and `test_cases`; retain their exact IDs in test metadata or
  docstrings.
- Target automation repository, product repository evidence, and environment
  policy from the Project Profile.
- An immutable `rigor-test` runtime revision selected by the Project Profile.

Read [references/framework-contract.md](references/framework-contract.md) before
creating or restructuring a Web automation repository. Read
[references/testcase-patterns.md](references/testcase-patterns.md) before writing
or changing Playwright tests. Read
[references/dev-extreme-grid.md](references/dev-extreme-grid.md) when driving
DevExtreme grids, [references/echarts-canvas-interaction.md](references/echarts-canvas-interaction.md)
when a chart is canvas-rendered and must be read by option rather than DOM, and
[references/suite-performance-profiling.md](references/suite-performance-profiling.md)
when the suite is slow or flaky under load.

## Workflow

1. Classify the requested operation as `bootstrap`, `generate`, `validate`, or
   `execute`. A request may contain more than one operation.
2. Reuse the declared Web automation repository and its Page/Component Objects.
   Bootstrap only when the Project Profile declares an empty Web automation
   repository and explicitly selects this implementation. Run `agent-next
   prepare-automation --automation-target web` with the ready classification,
   test-case, implementation, and Run IDs; Core resolves this Skill's
   `provider.yaml` and selected repository. When invoking the scaffold directly,
   pass explicit
   `--destination`, `--project-name`, `--runtime-url`, and immutable
   `--runtime-revision` values; it refuses to overwrite a non-empty destination.
3. For `generate`, implement the smallest observable browser flow that proves
   the testcase oracle. Preserve `REQ/BR/RISK/TP/TC` provenance and keep product
   selectors, authentication, data preparation, and routes in the generated
   business repository.
4. Use the runtime's `web_page` fixture for ordinary pages. Register manually
   created pages with `web_observer.observe(page)` before fallible setup so
   failures retain screenshots, redacted URL metadata, console logs, and page
   errors.
5. For `validate`, collect the narrow test selection, run framework unit tests
   that do not require a shared environment, and inspect failure artifacts.
   Collection success alone is not execution evidence.
6. For `execute`, load endpoints and credentials only from the declared
   environment. Ask for confirmation immediately before using a shared
   environment or mutating shared data.
7. Record implementation files, source coverage, validation commands, runtime
   revision, execution boundary, and remaining gaps in the
   `automation_implementation` artifact.

## Auditing a case that already passes

A green case is a claim, not evidence. Walk its numbered expected results against
the assertions and tighten whatever cannot fail:

- A missing step is not a complete case. A hybrid case whose page half runs while
  its API half is unasserted is partial coverage; a step that needs a write is a
  named gap. Never infer completeness from the classification column.
- Never select a UI group by position (`buttons[-2:]`, "the last two"). Cut the
  group at the boundary the product itself uses and assert its exact member list.
  Read that boundary from the inline declaration, not computed style: on a flex
  child `getComputedStyle(...).marginLeft` resolves `auto` to `0px`, so an
  `=== 'auto'` search lands the whole row in the wrong group.
- Measure the element the requirement names: a "centered dialog" measured on the
  full-viewport mask is always true; measure the inner card's centre.
- Assert structure per section rather than one substring over the container's
  text; a button relocated into the footer must not satisfy a section assertion.
- A timeout far larger than the measured time asserts nothing: pin each to the
  baseline ×10 and attach the elapsed time.
- Prove a tightened assertion can fail before calling it verified — run it, read
  a red the loose version never produced, fix your own helper first, then re-run
  the whole selection once and quote that single junit.
- Keep a probe script that dumps the raw values a helper returns (button list,
  per-section texts, geometry) so the report quotes what is locked.
- A performance case must cover the shipped state: import-then-operable proves the
  in-memory path only; after saving, the page reloads and renders every row.

## Running the project's own suite

- Invoke the repository's own interpreter (`.venv/bin/python -m pytest`), and
  clear injected `PYTHONPATH`: `env -u PYTHONPATH .venv/bin/python -m pytest ...`.
- A browser suite costs tens of seconds per case. Run batches as a tracked
  background job that writes both the junit and the log, then poll the log — never
  pipe pytest through a pager or run it in a truncating foreground call.
- Never report "all cases ran" from per-file batches plus spot re-runs: run the
  whole selection once after the last fix and quote that single junit; otherwise
  say which cases ran before which fix.
- A shared Page Object change is accepted by the whole directory, not by the new
  cases: before pushing, run every sibling file under `cases/<story-dir>` and
  quote that junit. Classify sibling reds as yours even if they were red before.
- Porting a suite to a redesigned page: group reds by selector family, then make
  the old helpers delegate to the new implementation instead of rewriting cases.

## MVP boundary

- Use Playwright's locators and assertions rather than creating a parallel UI
  automation DSL.
- Do not copy product-specific Page Objects or cases from a reference project
  into the runtime or this Skill.
- Treat Allure, visual-model canvas interaction, component-library helpers, and
  CI providers as optional project extensions.
- A missing required element, failed click, unexpected navigation, or failed
  assertion is a failure, not an environmental skip.
