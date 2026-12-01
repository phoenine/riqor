# Extending the agent-next workflow / gate model

Prefer a DECLARATIVE rule over Core code when a phase's behaviour must change:
Core stays project-agnostic and workflow capabilities stay under `workflows/`.

## Add a capability for a capability-less phase

A phase is entered only with `agent-next run --capability <id>`; the id is the `id:`
field INSIDE `workflows/<entry>/capabilities/*.yaml`. If an intermediate phase has
no capability file (that is what blocks you from advancing it), add one:

```yaml
schema_version: 1
id: bug-decision-gate-review   # any kebab-case id not already used in the entry
workflow: bug-regression
phase: Decision Gate
produces: []
skill: test-case-design
side_effect: false
action_class: local_write
title: <one line, imperative>
```

`id` must be unique across the whole repository: copying an existing capability
name fails registration with `duplicate capability id`. `title` describes the
decision the capability makes, not the phase it sits in.

- `phase` must be a registered phase name and `skill` must exist at
  `skills/<skill>/SKILL.md`; a repo test asserts both.
- `produces: []` is allowed for phases that only collect a note.
- A `produces: []` capability is never selected by dependency resolution, so it adds
  no plan step.

Only if a phase genuinely cannot get a capability should you fall back to pinning
`state.phase` with `tools/run_state.py --phase ... --skill-receipt ...`.

## Add a declarative gate rule

1. `schemas/workflow.schema.json` — declare the field under `$defs.gate.properties`.
   The gate object is `additionalProperties: false`, so an undeclared field is a
   schema error. Example (decision-aware artifact requirement):
   ```json
   "decision_artifact_requirements": {
     "type": "object",
     "additionalProperties": false,
     "required": ["note_prefix", "required_artifact_types"],
     "properties": {
       "note_prefix": {"type": "string", "minLength": 1},
       "required_artifact_types": {"$ref": "#/$defs/string_list"},
       "exempt_values": {"$ref": "#/$defs/string_list"}
     }
   }
   ```
2. `tools/stage_gate.py` — implement the check in `check_phase_rules`; rules come
   from `load_phase_rules()` (each phase's `gate` dict) and run against the run
   state's `notes` / `artifacts`. Keep it generic — no workflow or product name in
   Core. Reuse the existing helpers (`has_note`, `has_optional_skip`, `artifact_types`,
   `present_types`).
3. `workflows/<entry>/workflow.yaml` — set the rule under the consuming phase's
   `gate:`.
4. `tests/test_stage_gate.py` — one test per branch (rule fires, exempt value passes,
   required note absent). The `valid_state(...)` helper auto-injects the predecessor's
   `gate_results` and re-mints the router receipt for the given phase, so a new-phase
   test only needs `entry` / `workflow` / `phase` / `notes` / `artifacts`.

## Verify

- `python -m unittest discover -s tests -p 'test_*.py'`.
- `agent-next doctor --project <profile>` prints `capabilities N`; keep it equal to
  the two hard-coded test assertions.
- After editing any `skills/<name>/SKILL.md`, re-mint the current run's phase
  receipts with `agent-next run --capability <id> --run-id <id>` (see the SKILL.md
  pitfall) — otherwise the live run's gate reports a sha256 mismatch.
