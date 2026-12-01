# Run State Recovery — resuming work that predates a run

Use when a feature's artifacts already exist under the Project Profile
`artifacts.root` but `outputs/<project>/runs/<run-id>/state.json` does not (the work was produced
outside agent-next).

## Rebuild the run in phase order

1. Create the run at the first phase (Intake):
   ```bash
   agent-next run --project config/<id>.yaml --workflow <workflow-id> \
     --capability <first-phase-capability> --run-id <run-id> --track <track>
   ```
   - `--project` accepts a Profile ID or YAML path. `--track` must be a
     Profile-declared track.
   - `--workflow` is the workflow **id** (`feature-quality`), not the README path —
     passing `workflows/<entry>/README.md` fails with `invalid workflow id`.
     Use the `id` declared inside each `workflows/<entry>/capabilities/*.yaml`.
   - This sets `phase`, `required_skills`, `loaded_skills`, and one `skill_receipts`
     entry per skill for the current phase. Re-running it for a later capability
     refreshes the receipts for that phase (stale or for-another-phase receipts
     block the gate).
2. Record the phase evidence:
   ```bash
   agent-next record --run-id <run-id> \
     --note "intake_input:<source>" \
     --knowledge-used "path=knowledge/...,purpose=..." \
     --knowledge-plan-status not_needed --knowledge-plan-summary "..." \
     --repository "kind=dev,name=<repo>,path=outputs/<project>/repositories/<kind>/<repo>,branch=<b>,commit=<sha>" \
     --repository-evidence "repo=<repo>,evidence_type=file,reference=<path-in-repo>"
   ```
   - `knowledge_plan.status` must resolve off `pending`
     (`not_needed|proposed|confirmed|rejected`).
   - `--repository` / `--knowledge-used` / `--repository-evidence` are comma-split
     `key=value`; no ASCII comma inside a value.
   - Any repo named in `--repository-evidence` needs a matching `--repository`
     record carrying `branch|tag|commit`.
3. Register the current phase's existing outputs using the recipe below. For a
   phase without outputs, use `agent-next gate --project <project> --run-id <run-id>`
   after recording its evidence.
4. Advance with `agent-next run ... --capability <next-phase-capability>` (id from
   `workflows/<entry>/capabilities/`, e.g. `document-risk-analysis`); the phase rule
   requires the predecessor gate to have passed. Advancing refreshes the new phase's
   `skill_receipts`.

## Register an existing artifact into the run

First record the existing file as a draft in the current run's artifact registry.
Pass the original inputs as `--source-artifact <id>@<revision>` when applicable.

```bash
agent-next register --project <project> --run-id <run-id> --scope <scope> \
  --artifact-id <artifact-id> --type <artifact-type> --content <existing-file>
```

`register` creates `outputs/<project>/runs/<run-id>/artifacts/<artifact-id>.json`. To make the
current phase's gate see the existing output, add its Run State entry using the
same ID, type, repository-relative path under `outputs/`, and source references.
From the repository root, use the state registration helper after the manifest
exists. Fill the sample values with the current run and artifact identifiers:

```python
from pathlib import Path
from tools.copy_template import register_artifact

if not register_artifact(
    state_path=Path("outputs/<project>/runs/<run-id>/state.json"),
    artifact_id="<artifact-id>",
    artifact_type="<artifact-type>",
    destination=Path("outputs/<project>/<scope-directory>/<scope>/<file>"),
    producer_phase="<current phase>",
    source_artifacts=[],  # Match the manifest's source references.
    evidence=[],
    validation_status="pending",
):
    raise SystemExit("Run State does not exist")
```

Run the artifact and phase checks before advancing. Publish the artifact only
when it is approved for downstream use:

```bash
agent-next gate --project <project> --run-id <run-id> --artifact-id <artifact-id>
agent-next gate --project <project> --run-id <run-id> --artifact-id <artifact-id> --mark-ready
```

Check that Inventory lists the artifact as `ready` before using it as a source.
For external inputs with no producer phase in the current run, register and
validate them as Inventory inputs. Run State association is for the phase's
own outputs in this recovery recipe.

## Artifacts must match their managed template

Every gate runs `check_templated_artifacts` over each `state.artifacts` entry, so a
managed-type artifact whose body does not satisfy its template blocks that phase's
gate even when the phase's own `artifact_types` list is met. Verify a body directly:

```bash
python -m tools.validate_artifact --artifact-file <file> --artifact-type <type>
```

Fix in place, preserving content, IDs, and sources (formatting normalization, not a
rewrite) — assert each replacement's hit count and keep a backup:

- `requirement_spec`: needs the marker `### Source Fidelity 与原子化规则`, and each
  `### REQ-###` needs `**需求陈述**` / `**依据**` / `**优先级**` / `**验收口径**`
  (not `**说明**` / `**来源**`). `**依据**` = `<依据类型> · <结论状态> · <来源定位>`
  with 依据类型 ∈ {明确来源, 用户确认, 待证假设}, 结论状态 ∈ {已确认, 待确认, 存在冲突};
  待证假设 cannot be 已确认.
- Neutralize literal `<...>` placeholders (the completion check rejects them); prefer
  `${VAR}-name` or plain words.

## Cross-artifact traceability

Every gate also lints traceability across loaded artifacts: each referenced
`REQ-/RISK-/TP-/TC-/AUTO-/BR-/Q-/SRC-###` must resolve to a definition in some
`state.artifacts` file (definition = a `### REQ-###` heading or a `| BR-### |`-style
table row). Define every ID you reference in the traceability table or `依据` lines,
or the gate fails with `dangling_reference`.
