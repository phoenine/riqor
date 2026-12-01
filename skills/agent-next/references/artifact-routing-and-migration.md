# Artifact routing and layout migration

## Canonical path shape

```text
outputs/<project>/features/<feature>/requirement-spec.md
outputs/<project>/features/<feature>/risk-analysis.md
outputs/<project>/features/<feature>/test-points.md
outputs/<project>/features/<feature>/test-cases.md
outputs/<project>/bugs/<bug>/change-scope.md
outputs/<project>/bugs/<bug>/regression-report.md
outputs/<project>/releases/<release>/acceptance-plan.md
```

Rules:

- Scope folder holds one feature/bug/release; every artifact for that scope lives
  in it.
- Filename is fixed per artifact type (`tools/artifacts.py` -> `ARTIFACT_FILENAMES`
  = template id + `.md`). No feature prefix, no Artifact ID, no revision.
- No track segment. A track (v1/v2/...) is recorded in run state and artifact
  metadata; it never selects a directory.
- `artifact_root / scope_directory / scope_id`: `scope_directory` is `features` /
  `bugs` / `releases` (from each `workflows/<entry>/workflow.yaml`). Scaffold
  builds exactly this path, so a hand-placed deliverable should match it.

## Month-layered feature scopes (profile extension)

Some profiles insert a month layer: `outputs/<project>/features/<YYYY-MM>/<feature>/...`
(ePVS §16.2; month = the feature's first `requirement-spec` production month). `bugs/`
and `releases/` keep no month layer.

`scaffold` cannot emit this shape — it builds `artifact_root / scope_directory / scope_id`
and `scope_id` must fullmatch `^[a-z0-9][a-z0-9._-]*$` (`tools/artifacts.py`), so a value
carrying the month segment (`2026-10/<feature>`) is rejected. If the Project
Profile uses this layout, put the managed template at the intended location and
use [Run State Recovery](run-state-recovery.md) to register the existing file with
`--scope <feature>` and its full repository-relative `--content` path. Associate
the output with its producing phase and validate it before publishing.

When a workflow README's Deliverable Routing table disagrees with the code and
README routing section, the table is the stale one — follow the code and correct
the table (all three workflow READMEs carry the same table).

## Migrating a legacy layout to canonical

Legacy trees may look like `outputs/<project>/<track>/<typedir>/<feature>-<type>.md`
(type dirs `requirements/`, `risks/`, `test-points/`, ... and feature-prefixed
filenames). To migrate:

1. **Back up first.** Back up the affected files under `outputs/` and their Run
   State and manifests under `runs/`. Capture the affected scopes' Inventory
   statuses before the move so they can be compared afterward.
2. **Build the mapping in a script, not by hand.** Classify only canonical `.md`
   deliverables under the known type dirs. Strip the type suffix to get the
   feature name; map `bug-<id>-<tail>` files to `bugs/<bug>/<canonical.md>`.
   Assert target paths are **unique** and ABORT on any collision.
3. **Exclude non-deliverables explicitly** and list them as decision buckets rather
   than sweeping them in: hidden dirs (`.mypy_cache`, `.DS_Store`), evidence/attachment
   files (`.log/.json/.csv/.xml/.png/.html/.py`), acceptance-test suites, unrelated
   top-level dirs, old/variant files (`*-_old.*`, `*-新版.*`), non-canonical bug files.
4. **Dry-run, then apply.** Print the move count and collisions; only then `mkdir -p`
   the parent, `rename` each file, and prune directories left empty.
5. **Remap references with the same path map.** Update each affected manifest's
   `content_path` and each corresponding `state.json` entry's `artifacts[].path`,
   including runs that attached the artifact as an input. Update path-valued
   evidence references and links in Markdown under `outputs/` and `knowledge/`.
   Keep the same artifact IDs and revision references for a path-only move.
6. **Verify the moved assets.** Confirm the updated paths resolve and compare
   `agent-next inventory --project <project> --scope <scope>` with the baseline.
   Check the affected run gates with `agent-next status --run-id <run-id>`.
   A path-only move preserves the content hash. If link edits or other changes
   alter the content, run the owning artifact gate again and explicitly publish
   the validated content. Verify dependent Inventory records before concluding
   the migration is complete.

Decisions to surface before moving (they change grouping, not just location):
whether to merge sibling folders (e.g. `<x>`, `<x>-component`, `<x>-functional`
that are really one feature), and how to place documents that are not a canonical
artifact type (a research note, a perf analysis) — keep the original filename under
its feature folder rather than forcing it into a type filename.

## Second pass: buckets, attachments, and junk

The step-3 exclusions are not discarded — once the canonical deliverables are in place
they are migrated too, otherwise the legacy `<track>/` roots survive (junk alone keeps
an emptied type dir alive):

- **Evidence / attachments** → the owning scope folder, `features/<feature>/evidence/<run>/`
  (or `bugs/<bug>/evidence/...`). Assign by who references them (grep); when nothing
  references a stray file, place it by subject and flag the guess.
- **Acceptance-test suites** → `releases/<release>/acceptance-tests/`, the release keyed
  by the version named in the suite itself.
- **Variants / non-canonical files** (`*-_old.*`, `*-新版.*`, non-canonical bug docs) →
  the scope folder, keeping the original filename.
- **`.assets` attachment dirs** move *with* their artifact and are renamed to the fixed
  pairing (`<feature>-requirement-spec.assets` → `requirement-spec.assets`); then rewrite
  the artifact's RELATIVE image links (`![..](<old>.assets/x.png)` →
  `requirement-spec.assets/x.png`). A requirement linking out to an external path
  (e.g. `../../Desktop/…`) is already broken — repoint it at the co-located assets.
- **Junk** (`.DS_Store`, `.gitkeep`, `.mypy_cache/**`) delete; then prune emptied dirs
  bottom-up and remove the now-empty track roots.

Then remap references again for the moved buckets (dir-prefix remap, longest key first,
plus the manual dir-level/narrative ones) and re-verify: no old path string anywhere under
`outputs/` or `knowledge/`, and every `assets/` image link resolves relative to its file.
