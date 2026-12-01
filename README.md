<p align="center">
  <img src="docs/images/2.png" alt="rigor logo" width="520">
</p>

# Riqor (Agent-next)

<p align="center">
  <strong>English</strong> | <a href="README.zh-CN.md">简体中文</a>
</p>

Riqor is an AI-assisted workspace for planning, producing, and validating
software testing work. Start with whatever you already have—a PRD, requirement,
code change, bug report, release baseline, or existing test cases—and tell Riqor
what you want to achieve. It identifies what can be reused, highlights what is
missing, and guides the work toward reviewable test deliverables.

You do not need to understand its internal workflows or begin from a fixed
stage. Riqor connects requirements, risks, test points, test cases, automation,
execution evidence, and reports so that results remain traceable as the project
changes.

Typical uses include:

- designing tests for a new feature;
- planning regression coverage for a bug or code change;
- organizing release acceptance and its supporting evidence;
- preparing API automation from reviewed test cases.

Riqor is designed to run in agent environments such as Codex and Hermes Agent.
The agent handles conversation and analysis, while the underlying `agent-next`
CLI records workflow state, checks dependencies, and enforces quality gates.
Remote writes and shared-environment changes still require explicit approval.

### Design and documentation

Agent-next is the project-agnostic workflow engine behind Riqor. The
[`Shop Platform quickstart`](docs/quickstart-shop-platform.md) walks the whole
chain end to end. Contracts live in `schemas/`, capabilities in `workflows/`,
and agent instructions in `skills/`; the implementation reuses the same
Workflow, Skill, Run State, Stage Gate, template, and validator chain
throughout the project rather than maintaining a parallel execution model.

## Architecture summary

The Core includes the path resolver, phase router, Run State
writer/schema/migrator, template copier, artifact validators, test-case
validator, Stage Gate, and these project-agnostic capabilities:

- Project Profiles
- Artifact metadata
- Declarative Capabilities
- Declarative Workflow manifests and Stage Gate rules
- Schema-validated automation providers
- Knowledge bootstrap layout
- Artifact inventory and stale propagation
- Scope-aware dependency planning

The repository provides generic `requirement-analysis`, `test-analysis`, `test-case-design`,
`automation`, `test-execution`, `reporting`, `release-acceptance`, and
`zentao-sync` Skills.
Capabilities now reference their authoritative Workflow, Phase, and Skill.
Each `workflows/<id>/workflow.yaml` owns its phase order, documents, output
scope directory, and phase-specific Gate rules. Automation Skills expose a
schema-validated `provider.yaml`; Doctor and preparation share one loader.
Product-specific automation and data rules belong in downstream Project
Profiles or private extension packages, not this repository.
`inventory`, `run`, `status`, `explain`, `scaffold`, and `gate` use the same
execution chain. Artifact identity, revisions, and traceability
live in `outputs/<project>/runs/`, next to that project's deliverables. No
parallel Adapter SDK or second execution-state model is developed.

## Migrated execution infrastructure

The compatibility commands remain directly runnable behind the unified CLI:

```bash
python -m tools.run_state --help
python -m tools.copy_template --help
python -m tools.validate_run_state --help
python -m tools.stage_gate --help
```

For new run state, use Project Profile identity instead of the legacy product
line:

```bash
python -m tools.run_state \
  --run-id demo \
  --project-id shop-platform \
  --track storefront \
  --entry feature-quality \
  --phase Intake
```

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
```

Fill only the local values you need. The root `.env` holds tool credentials
shared by every project (ZenTao, GitLab, Lark); each project keeps its own
targets in `outputs/<project>/.env` beside its artifacts, which overrides the
root file for that project only. The CLI never overwrites variables supplied by
the current shell or CI. Groups are optional: fill the ones your sources need
and leave the rest empty. `agent-next env --advise` lists each detected group
with its CLI and skill, `env --declared` shows every name declared by
`.env.example`, and `env --project <id> --group ZENTAO` checks one group
without exposing values.

## Use with Codex or Hermes

Agent-next combines agent-facing Skills with a deterministic local CLI. After
completing the setup above, expose the repository's bundled Skills through the
cross-agent project directory:

```bash
mkdir -p .agents
ln -s ../skills .agents/skills
```

Run these commands from the repository root. The symlink keeps the Skills in
their source location, so updates in `skills/` are immediately available to
the agent. If `.agents/skills` already exists, reuse or replace it deliberately
instead of running the link command again.

### Codex

Start Codex in the repository, use `/skills` to confirm that `agent-next` is
available, then invoke it explicitly with `$agent-next` or describe a matching
testing-engineering task and let Codex select it:

```text
$agent-next inspect the available inputs and plan the test_cases goal for checkout
```

Codex also reads the repository's `AGENTS.md`, which defines the project
contracts and required verification commands.

### Hermes Agent

Hermes discovers project-local Skills under `.agents/skills`. Trust the cloned
repository once, then start a new session and invoke the router Skill as a slash
command:

```bash
hermes skills trust
hermes chat -q "/agent-next inspect the available inputs and plan the test_cases goal for checkout"
```

The router loads only the downstream Skills required by the selected workflow.
Both hosts can then use the `agent-next` CLI for inventory, planning, Run State,
artifact creation, and Stage Gates. Remote writes and shared-environment or
shared-data changes remain explicit confirmation boundaries.

For host-specific behavior, see the official [Codex Skills documentation](https://developers.openai.com/codex/skills)
and [Hermes Agent Skills documentation](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/skills.md).

## Validate the example project

```bash
agent-next doctor --project config/project.example.yaml
```

Expected result:

```text
OK project shop-platform
OK knowledge index outputs/shop-platform/knowledge/_index.md
OK capabilities 23
OK artifact templates 16
```

## Initialize a new project

Create an empty project with the standard knowledge structure:

```bash
agent-next init \
  --project-id my-product \
  --name "My Product" \
  --track web \
  --track backend \
  --default-track backend
```

`init` seeds `outputs/<project-id>/knowledge/` with a contract-ready skeleton
rather than an empty directory: an L1 router `_index.md` (routing table plus
the `sources` explanation), `_sources.yaml`, `_gaps.md`, `README.md` (the
knowledge model), `_page-template.md` (an accepted page that only needs its
placeholders replaced), and `domains/general/_index.md` as the L2 index of the
starter domain. A new project therefore passes `agent-next doctor
--project my-product` before it has any confirmed knowledge page.

Register existing background documents during initialization:

```bash
agent-next init \
  --project-id my-product \
  --name "My Product" \
  --source docs/product-prd.md
```

Sources must already exist under the repository root. They are registered in
`outputs/<project-id>/knowledge/_sources.yaml` but are not treated as confirmed
knowledge. `init` refuses to overwrite an existing Project Profile or knowledge
root.

Skeleton files are structural, not knowledge pages: `_index.md`, `_gaps.md`,
`_sources.yaml`, `_page-template.md`, and `README.md` (plus per-domain
`_index.md`) are excluded from page validation, so an empty knowledge root
reports `knowledge pages none (index only)`. Once a project has body pages,
`doctor` also requires `knowledge/backlinks.md`; regenerate it after changing
`depends_on`:

```bash
python -m tools.knowledge backlinks --root . --knowledge-root outputs/my-product/knowledge
```

Projects that generate API automation declare it in their Profile: a
`repositories.automation` entry plus an `integrations.<name>` block naming the
capability and skill. `init` does not write one for you — the Profile is the
place that says which repositories a project owns.

Profiles created here live in `config/<project-id>.yaml`, together
with an `outputs/<project-id>/.env.example` naming the project-scoped
variables. Any command that takes `--project` also accepts the bare profile id,
so a repository can hold several projects without long relative paths:

```bash
agent-next doctor --project my-product
agent-next plan --project my-product --workflow feature-quality --scope checkout --goal test_cases
```

This writes an API-capable repository entry and an immutable
`rigorpath-api-test` runtime revision into the Project Profile. It does not
download anything during initialization. After an automation classification is
reviewed, prepare the thin consumer project with:

```bash
agent-next prepare-automation \
  --project iot-ops \
  --classification-artifact AUTO-CLASS-001 \
  --test-cases-artifact TC-SUITE-001 \
  --implementation-artifact AUTO-IMPL-001 \
  --run-id automation-login
```

Both input artifacts must already be registered and ready. To prepare
automation, the classification must name the selected suite's `id@revision`
as a source, and every eligible case must exist in that suite. Only `A0` or
`A1` rows whose target is `api` or `hybrid` trigger preparation, and every
eligible row must name the selected repository as its destination.
The selected Skill provider creates `outputs/iot-ops/repositories/automation/iot-ops-api-test`
and resolves its pinned dependency. The command then creates a draft
`automation_implementation` artifact in the same Run State. Use `--no-install`
for an offline scaffold.

Project knowledge is optional for users. `init` creates an empty internal
context skeleton so a new project can start from only a description or PRD.
When requirement work finds stable reusable knowledge, record a proposal file
based on `templates/knowledge/knowledge-proposal.yaml.tmpl`:

```bash
agent-next record \
  --run-id checkout-requirement \
  --knowledge-proposal outputs/shop-platform/runs/checkout-requirement/order-timeout.yaml

agent-next knowledge \
  --project config/project.example.yaml \
  --run-id checkout-requirement \
  --source-artifact REQ-checkout-001
```

The second command previews names and target paths only. If the user explicitly
chooses “confirm requirement and persist knowledge”, apply those listed
proposals with `--confirm`; confirming the requirement alone leaves them
proposed. Sources can be `requirement_spec`, `change_scope`, `bug_report`, or
`regression_report`; the last three require a passed `execution_record` in the
same run, so a defect or change only reaches the knowledge base once verified.

Existing pages are never overwritten implicitly. To change one, write the
proposal with `intent: revise` and the page's current `target_revision`
(`sha256:...`); the old body is archived under `knowledge/.history/` and a
mismatched revision is refused.

The same `record` command records structured Stage Gate evidence without using
the compatibility Run State script directly:

```bash
agent-next record \
  --run-id checkout-risk \
  --repository kind=dev,name=shop,path=outputs/shop-platform/repositories/product/shop,commit=<sha> \
  --repository-evidence repo=shop,evidence_type=commit,reference=<sha>,supports=RISK-001 \
  --required-env api \
  --checked-env api \
  --target staging \
  --confirmation id=CONF-001,action=shared_environment_execution,status=confirmed \
  --trace from=REQ-001,to=RISK-001,relation=analyzed_by
```

## Inspect artifacts and plan a goal

Each project owns one workspace, `outputs/<project>/`. Deliverables sit directly
under it per scope; run state, knowledge, and repository clones sit beside them:

```text
outputs/<project>/
├── features/<requirement-name>/     # deliverables
├── runs/<run-id>/                   # state.json, artifacts/*.json
├── knowledge/                       # knowledge base + _index.md + _sources.yaml
└── repositories/{automation,product,tools}/<name>/
```

Artifact metadata lives under `outputs/<project>/runs/<run-id>/artifacts/*.json`.
Each artifact belongs to a `scope_id`, such as a feature, bug, or release scope.

```text
outputs/<project-id>/features/<requirement-name>/requirement-spec.md
outputs/<project-id>/features/<requirement-name>/risk-analysis.md
outputs/<project-id>/features/<requirement-name>/test-points.md
outputs/<project-id>/features/<requirement-name>/test-cases.md
outputs/<project-id>/bugs/<bug-id-or-name>/regression-report.md
outputs/<project-id>/releases/<version>/acceptance-report.md
```

Artifact IDs and revisions are deliberately absent from user-facing filenames.

```bash
agent-next inventory \
  --project config/project.example.yaml \
  --scope checkout

agent-next plan \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --scope checkout \
  --goal test_cases
```

The example starts with only a ready PRD. The plan therefore explains the Intake
gate plus four artifact-producing steps needed to reach `test_cases`. A plan
always starts at the workflow's first phase and includes every phase gate up to
the goal, because each gate requires its predecessor to have passed; a phase
whose artifacts already exist shows up as a gate-only step. When more than one
Workflow Pack is installed, select one with `--workflow <pack-id>`;
Agent-next will not guess between packs.

`plan` without `--run-id` is read-only. With `--run-id` it persists the goal,
the steps, the scope, and the `id@revision` of each reused artifact. The target
run must already exist and match the Project Profile, Workflow Pack, and any
previously planned scope. Preparing a planned phase attaches its pinned
artifacts to the run for the gate. Re-run `plan --run-id` if a pinned revision
becomes unavailable or the stored plan predates reuse tracking. Each step also
names its external inputs as `id@revision`; when two ready artifacts of the same
type exist, the plan blocks until one revision is chosen instead of guessing.

## Prepare a run, create an artifact, and validate the phase

Start with the planned Intake gate. This records the authoritative Workflow,
Phase, required Skills, and hash receipts; it does not perform a remote action:

```bash
agent-next run \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --capability feature-intake \
  --run-id checkout-requirement \
  --track backend

agent-next record \
  --run-id checkout-requirement \
  --knowledge-plan-status not_needed \
  --knowledge-plan-summary "The current project knowledge is sufficient" \
  --knowledge-used path=skills/requirement-analysis/references/intake-sources.md,purpose=intake \
  --note intake_input:PRD-checkout-001

agent-next gate \
  --project config/project.example.yaml \
  --run-id checkout-requirement
```

After Intake passes, move the same Run State to the first artifact-producing
step and scaffold its declared template:

```bash
agent-next run \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --capability requirement-specification \
  --run-id checkout-requirement \
  --track backend

agent-next scaffold \
  --project config/project.example.yaml \
  --workflow feature-quality \
  --capability requirement-specification \
  --scope checkout \
  --artifact-id REQ-checkout-001 \
  --run-id checkout-requirement \
  --source-artifact PRD-checkout-001@1 \
  --track backend
```

Fill the generated Markdown, update the Run State evidence required by the
Workflow phase, then validate it:

```bash
agent-next gate \
  --project config/project.example.yaml \
  --artifact-id REQ-checkout-001 \
  --run-id checkout-requirement \
  --mark-ready
```

`scaffold` delegates to the inherited managed template copier and registers the
artifact in the same Run State. `gate` delegates to the artifact-type validator
and strict Stage Gate; a pass records `validation: passed` on the phase's
artifacts and mirrors it into their manifests, so the Run State and the manifest
cannot drift apart. A failing gate records the failure in `gate_results` and
appends an event; it does not rewrite an artifact verdict that already passed. The gate also holds
the recorded `plan` and `current_capability` to the phase the run is in. The
compatibility gate infers the repository root from a state file under
`outputs/<project>/runs/`; pass `--root <repo>` to override that inference.
`--mark-ready` publishes exactly one artifact: it is refused
without `--artifact-id`. It additionally stamps `status: ready` and the
content hash. It refuses ready when the template is untouched or still
contains placeholders, upstream
revisions changed, sources are not ready, the predecessor phase has not passed,
or required knowledge/repository/confirmation evidence is missing. A successful
ready transition records the deliverable SHA-256. Inventory marks changed
content stale. Republishing changed content increments the revision, so
downstream artifacts still referring to the earlier revision remain stale.

Publishing is bound to the phase the run is in: an artifact produced by an
earlier phase is refused with the phase it belongs to, so a later phase cannot
quietly re-stamp it. To redo a published artifact, reopen it with
`scaffold --revise` (same id, content kept, revision bumped, verdict cleared)
and publish it again under its own phase.

A stage gate also fails when a source artifact has moved on: an artifact that
pins `PRD-001@1` while the inventory holds revision 2 is reported as
`pins PRD-001@1, but PRD-001 is at revision 2`. Repair it with
`scaffold --revise --source-artifact PRD-001@2` and republish; a registered
input is upgraded the same way with `register --revise`.

When one artifact type has several ready candidates, `plan` stops instead of
guessing. Choose the one the plan should use with
`plan --input PRD-002@1` (repeatable), and the step's `INPUTS` records that
exact revision.

Inspect the live state and the reason for every blocker:

```bash
agent-next status --run-id checkout-requirement
agent-next explain --run-id checkout-requirement
```

## Fetch repositories for a feature

Keep project-wide settings in the Profile and shared GitLab configuration in
the root `.env`. A Profile that lists `repositories` together with
`forge.env_group: GITLAB` derives clone URLs from `GITLAB_BASE_URL`,
`GITLAB_PROJECT_NAMESPACE`, and `GITLAB_PRIVATE_TOKEN`; `--dry-run` prints the
resolved URL before anything is cloned. When a feature needs specific source
code, select repositories for an existing run instead:

```bash
agent-next env --project my-project --advise
agent-next repositories --project my-project --run-id feature-checkout --dry-run \
  --repo 'id=api,url=https://gitlab.example.com/team/api.git,branch=main'
agent-next repositories --project my-project --run-id feature-checkout \
  --repo 'id=api,url=https://gitlab.example.com/team/api.git,branch=main' \
  --repo 'id=web,url=https://gitlab.example.com/team/web.git'
```

Repeat `--repo` for each repository the run needs. The command puts checkouts
under `repositories/product/<run-id>/` and records their paths and actual Git
commits in Run State. `--only <repo-id>` syncs a subset of the Profile list,
and `repositories --project <id> --dry-run` shows the derived remotes.

### Compare the published skills with a working profile

`python -m tools.agent_next skills` diffs this repository against a skill
profile kept outside it, and writes to neither side. The profile root is always
explicit:

```bash
.venv/bin/python -m tools.agent_next skills \
  --profile-skills ~/.hermes/profiles/<profile>/skills
```

`--extra-skills` lists the profile-only skills, `--ignore <file>` accepts
`skill/path/reason` rows, and `--fail-on-drift` turns a diff into exit code 1
for CI.

## Run tests

```bash
.venv/bin/ruff check .
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
.venv/bin/python -m tools.agent_next doctor --project config/project.example.yaml
```

CI runs the same three commands on Python 3.12. `tests/test_smoke_pipeline.py`
walks the shipped example end to end (register → intake gate → requirement
specification → published artifact → doctor) in a temporary workspace, so the
cross-module paths are covered by the unit suite too.

## Repository map

```text
config/               Project Profile registrations
outputs/              Project workspaces: deliverables, runs, knowledge, repositories
workflows/            Declarative workflow capabilities
skills/               Agent-facing workflow instructions
templates/            Managed .md.tmpl sources for knowledge and artifacts
                      (knowledge/standard-product/ = init skeleton)
schemas/              Public JSON Schema contracts
tools/                Core engine, validators, state tools, and CLI
examples/             Sample inputs used by the docs
docs/                 The quickstart and its images
tests/                Unit and contract tests
```

The repository is the runtime boundary. Core code intentionally lives in
`tools/`; there is no separate `src/agent_next/` package tree. An editable
install only provides the `agent-next` command for this checkout.
