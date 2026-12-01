---
name: zentao-sync
requires_env: [ZENTAO]
cli: zentao
description: Read or synchronize ZenTao requirements, tasks, bugs, test cases, comments, statuses, attachments, and external IDs through zentao-cli, with preview and explicit confirmation before writes.
---

# zentao-sync

Use this skill for ZenTao interaction. Read actions may support intake; write
actions require explicit user confirmation.

## Required Reading

- Use the route and blockers already returned by `agent-next explain`; do not
  reopen the workflow index, selected README, or full Stage Gate audit guide.
- If no routed Run exists, return to `agent-next` to create one.
- `references/zentao-sync-rules.md` before uploading, updating, backfilling, or
  verifying ZenTao test cases or bugs.
- `references/zentao-v1-data-model.md` when querying or interpreting ZenTao v1
  entities, pagination, or sort behavior.

## Credentials and re-login

- The environment may already hold credentials (`ZENTAO_URL`, `ZENTAO_PASSWORD`);
  `zentao profile` shows the account. Re-login yourself
  (`ZENTAO_ACCOUNT=<account> zentao login --useEnv --silent`) and continue — do not
  ask the user to log in by hand or paste what the CLI can fetch.
- The v1 token expires: it is bound to the server's PHP session, so its lifetime
  is `session.gc_maxlifetime` (1440 s by default). The CLI raises `E1004` and asks
  for `zentao login`; it does not re-login for you and has no TTL switch. Log in
  before long collections and have each call path re-login once and retry on
  `{"error":{"code":"1004"}}`. Expiry the script can fix is not a question for
  the user.
- `--useEnv` accepts only the CLI's own key names. Use
  `agent-next env --project <id> --group ZENTAO` and check variable names in
  the selected `outputs/<project>/.env` and root `.env`. Common repositories use
  `ZENTAO_BASE_URL` / `ZENTAO_USERNAME`, which the CLI does not read; a mismatch
  logs in with an empty string and looks like invalid credentials.
- Keep the password out of argv. Use the project environment loader in the
  launcher, map any CLI-specific key names there, and pass the environment to
  `zentao login --useEnv`. Do not strip quotes with
  `cut`/`tr`/`sed` and splice them into the command line — nested quoting breaks
  the command and reads like a credential failure.

## Reading objects

- Read a ticket with `zentao <object> <id>`; bug has no `view` subcommand
  (`zentao bug view <id>` reports `unknown command`). Read it before judging from
  the title.
- Comments and resolution notes live in `actions[]`: `--format=json` returns
  object fields without comments, `--format=raw` returns
  `{bug: {...}, actions: [{date, actor, action, comment}, …]}`. Some CLI/server
  combinations return `raw` without the `actions` key at all — that is not
  evidence that no comment exists.
- List endpoints apply a silent default status filter (bugs default to unclosed).
  State the filter you relied on, and when a join key matters, check its fill rate
  on the full data set before trusting it.
- A relationship can have a reverse direction (`task.fromBug` complements
  `bug.task`); the two directions measure different things, so check both before
  declaring a join unusable. A relationship visible on a web page still needs a
  reachable endpoint before it can back a metric.
- Join keys, per-object date fields, and CLI/server compatibility:
  `references/zentao-v1-data-model.md`.

## Inputs

- ZenTao IDs or search criteria.
- Confirmed local artifacts to sync.
- Credentials and product/module mappings selected by the Project Profile or
  repository-root `.env` / process environment; never record secret values in
  artifacts or Run State. Use `agent-next env --group ZENTAO` to inspect
  presence without printing values.
- User confirmation for write actions.

## Outputs

- ZenTao read summary.
- Sync plan.
- Upload/update result.
- Backfilled IDs or verification result.
- Traceability between local artifact IDs and ZenTao IDs.

## Do Not

- Do not create, update, delete, upload, or change status without confirmation.
- Do not implement a second ZenTao client; use `zentao-cli`.
- Do not invent unset field values on update; with zentao-cli ≥ 0.1.7 pass only
  fields you intend to change (testcase update still requires `--title`). Follow
  `references/zentao-sync-rules.md`.
- Do not treat a failed search as proof that an item does not exist.
- Do not generate test cases; use `test-case-design`.
