# Automation classification rules

Classify from the core oracle, not from the setup path or feature surface.

## Levels

| Level | Meaning | Next action |
|---|---|---|
| `A0` | Deterministic, observable, controllable, and repeatable with existing support | Implement or execute |
| `A1` | Suitable, but missing a verified contract, fixture, identity, selector, hook, or isolated data | Resolve the named dependency first |
| `M0` | Automation can collect evidence, but a human judgment remains essential | Automate evidence collection only |
| `N0` | Automation is unsafe, uneconomic, unstable, or has no reliable oracle | Keep manual or record `not_recommended` |

## Targets

- `api`: the decisive oracle is an HTTP contract, status, response field, backend
  rule, authorization result, or data transition observable through an API.
- `web`: the decisive oracle is DOM rendering, interaction behavior, navigation,
  accessibility, responsive layout, or browser-only state.
- `hybrid`: both API/network and browser oracles are essential. A UI-only setup
  step does not make an API case hybrid.
- `data_verification`: the decisive oracle is a datastore, event, file, or batch
  result and neither HTTP nor browser behavior is the subject.
- `manual_only`: a human judgment is essential and assisted evidence is enough.
- `not_recommended`: technically possible but its maintenance cost, instability,
  or risk exceeds its regression value.
- `blocked`: classification or implementation lacks required evidence or access.

An explicit test-case type is evidence, not an override. Prefer the core oracle
when the label and expected results conflict.

## Required decision evidence

For each `TC-###`, record:

- level and target;
- core oracle;
- missing dependencies or `none`;
- side effect and isolation/cleanup expectation;
- existing automation match;
- concise decision basis;
- selected destination repository or `none`.

Check existing coverage before proposing generation. Do not classify malformed
or untraceable cases as ready. Destructive behavior does not automatically make
a case `N0`; it may be `A1` when an isolated environment and verified cleanup
can make execution safe.

### Prove the write can be reverted before calling it `A0`

A case whose core action CREATES an entity (new site, new tenant, new model) is
only `A0` if the created object can actually be removed again. Check the delete
path in code, not the existence of a `DELETE` route:

1. Read the resource's delete endpoint and the service method behind it — what
does it cascade to?
2. Read the change logs for the foreign keys pointing at the new row
   (`src/main/resources/config/liquibase/**` `addForeignKeyConstraint`): JHipster's
default has no `onDelete` cascade, so a child table the service method does not
touch (e.g. `message_type.installation_id`, `article.installation_id`) blocks the
delete with a constraint violation.
3. If the delete cannot succeed, the entity — plus everything created with it —
is permanent residue in a shared environment. That makes every creating case
`A1` with the dependency named as「可接受的残留处置」, **not** `A0` with a caveat.
   Write the residue into Side Effect as `manual_confirmation`, say it in the
   summary and the 执行边界 section, and keep the cases' code ready but unexecuted
   until the user rules on the environment and the residue.

Do not "solve" it by adding a delete call to the test: a delete that the
environment rejects turns into a false negative every run, and the failure looks
like a product defect rather than a known cleanup gap.

### Existing-coverage cells must be readable without a follow-up question

`命中 / 部分命中 / 未命中` are verdicts, not evidence. In every `match` or
`partial` row, write WHAT already exists down to the anchor — the file and line
of the reusable navigation helper, Page Object method, or fixture — and then the
piece that is absent, which is normally the assertion face. A cell holding only
`部分命中` is unreadable to whoever reads the table: they ask what it means, and
the answer (「路径有、断言没有」) is precisely the fact that separates `A0` from
`A1`. Put both halves in Decision Basis, e.g. `07-cycle-time 已有下钻与柱点击
（test_s07_cycle_time.py:27 的 test_cycle_time_overview，断言只有 tabs / 摘要 /
canvas 存在性，见 :56 / :72 / :83）；无 tooltip 文本断言`.

Apply the same standard to `未命中`: say what is missing entirely — no entry
point for that view at all, or the repository is not present locally — so it is
never read as a weaker `部分命中`. The three tokens are a scale of what can be
reused, not of how likely the case is to fail.

### Prove the capability exists before writing `A0`

`A0` means "with existing support". Open the automation repository and prove the
support for THIS request shape; a suite that covers the endpoint does not cover a
different transport, and a green row in an earlier artifact is not evidence.

- Read the client/helper signature the case would call — not the directory name
  and not the fact that sibling cases exist. A client exposing only
  `params/json/data/headers` cannot send a multipart file upload, so every upload
  case is `A1` whose dependency is that one hook, with 「补上后转 A0」 in Decision
  Basis — even when the endpoint itself is already covered by a PUT case.
- For `web`, confirm the Page Object, selector, and navigation entry actually
  exist: grep the page-object tree for the view name. An empty hit means from
  scratch, and "from scratch" includes the settings/menu entry, not just the page.
- Verify every `path:line` cited in Existing Coverage resolves: `grep -n 'def test_'`
  on the case file. Line numbers copied from an earlier round point at a
  neighbouring test after any edit above them.
- Read the Project Profile rather than an earlier摘要: `tracks` / `default_track`
  from the profile file, and `ls` every declared automation path — a profile may
  declare a suite that is not checked out (the work then lands in its sibling,
  and Destination must name the directory that exists).
- One missing hook shared by N cases is ONE dependency, not N blockers. Report the
  work as "one framework change + N cases", keep the rows `A1` until the hook
  lands, and do not write `A0` with a caveat buried in the generation plan.

### 依赖是事实，目的地是复数

- Name a dependency only after checking whether the existing toolchain already
  does it: a stdlib encoder, an existing fixture, or a helper the suite already
  imports is not a dependency. Writing 「需要能生成 GBK 文件的测试工具」 sends the
  next session hunting for a package when one line of code covers it, and the row
  stays `A1` for a reason that is not true.
- Data already collected by a probe is not a dependency either: when the measured
  response for that input already exists, the case is writable now and the row
  belongs at `A0`.
- `hybrid` means both oracles are load-bearing, so Destination must name BOTH
  repositories and split the assertions: `<api-repo>（接口耗时）+ <web-repo>（页面
  可操作性）`. A hybrid row carrying one destination reads as a copy-paste slip and
  hides which half still needs a Page Object.

### 等级改判要横扫四处，不是只改表格

When a re-review changes a level or target rather than adding a case, the same
pass must update: the row itself, the summary 等级分布 counts, the conclusion
sentence that quotes those counts, and the last column of 可追溯关系. Change only
the table and the摘要 keeps asserting the old split — and those counts are exact
declarations a reader verifies with one command. Recompute them by parsing the
`用例分类` table, never by hand.
