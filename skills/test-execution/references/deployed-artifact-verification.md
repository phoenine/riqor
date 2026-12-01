# Verifying a deployment-level assertion against the live deployment

Use when a case's acceptance scope IS the deployed topology — a cross-service
link, a multi-replica safety property, a data contract on live rows. A
self-provisioned stand-in (ephemeral DB, offline unit, hand-built schema
fixture) proves only the code; the deployment tier is proved with the deployed
ARTIFACT and the real DATA.

## Reach a managed database the workstation cannot open a session to

A managed RDS often completes the TCP handshake from the workstation but times
out during the PostgreSQL/SSL exchange (whitelist / handshake), while an on-prem
host reaches it fine. Do not record "database unreachable" from the local
attempt — tunnel through the host that can reach it, so credentials stay local:

```bash
sshpass -e ssh -o ExitOnForwardFailure=yes -N -L 15432:<db-host>:5432 <user>@<onprem-host>
# then connect to 127.0.0.1:15432 with the workstation .env credentials
```

- Open read-only: `conn.set_session(readonly=True, autocommit=True)`. Deployment
  verification reads; it never writes the live database.
- `sslmode`: a "server does not support SSL" error over the tunnel means the
  tunnel terminates plain — use `prefer`, not `require`.
- A `SELECT DISTINCT` over a huge partitioned table times out; narrow to a
  recent time window (a few partitions) instead of scanning the whole table, and
  set `statement_timeout` as a guard.
- Run the tunnel as its own background process and kill it once the case is
  judged; it is scaffolding, not deliverable state.

## Run the DEPLOYED artifact, not a local build

Take the jar the running pod actually loads (`kubectl cp <ns>/<pod>:<path>/<app>-bundled.jar`)
— the point is to exercise what ships.

- The deployed image may run a NEWER JVM than the workstation JDK. Read the
  class-file major version (bytes 6–7 of any `.class`) BEFORE compiling: a
  version the local `javac` cannot read fails as `cannot access <Class>` /
  `找不到符号`, which looks like a missing class but is a bytecode-version
  mismatch.
- When it is newer, compile a probe that references the deployed class only by
  REFLECTION, targeting the workstation's own release:

```java
Class<?> c = Class.forName("<fqcn>");
Method m = c.getMethod("<method>", String.class, long.class, long.class);
System.out.println(m.invoke(null, /* real args */));
```

```bash
javac --release 11 Probe.java             # workstation javac, no jar on classpath
kubectl cp Probe.class <ns>/<pod>:/tmp/   # an older class version runs on the pod's newer JVM
kubectl exec -n <ns> <pod> -- java -cp <pod-jar>:/tmp Probe
```

- Never report "cannot verify against the deployed artifact" because the local
  toolchain is older — the pod's own JVM is the correct runtime and is
  reachable.

## Find the deterministic identity in the real data

A deterministic hash id usually lands in a jsonb CONTROL block rather than a
column: for a v2 pipeline, `metadata['_pipeline_v2']` carries `schema_version`,
wait/control keys, and a `coverage` array whose entries hold `cycle_id` /
`range_id` (the deterministic UUID) plus a `boundary_key` that IS the canonical
identity input array.

- A two-sided (cross-language) claim needs BOTH sides: the deployed artifact's
  function on real inputs AND the deployed pipeline's own persisted products
  recomputed from the inputs they recorded. One side alone is not
  cross-language agreement.
- A row's serial primary key is not the deterministic identity — read the
  insert path before treating a stored integer id as the hashed one.
- Confirm WHICH COMPONENT computes the identity before pulling an artifact: the
  identity helper may live in a SIBLING repo's module (the writer), not the
  ingress/gateway — so the first container you inspect can legitimately lack the
  class, and `jar tf | grep <Class>` returning nothing is a wrong-container
  signal, not a missing feature. Locate the producing class in the source tree
  first, then pull the jar from the pod that runs THAT component.
- Confirm WHICH revision is live first: `pg_stat_activity` `application_name`s
  give the running replica set, and the persisted control metadata's structure
  should match the baseline code's writer. Do not judge the deployment from a
  guess about its revision.

## A component fixture is not the production schema

The consuming repo's per-component SQL file is often a partial fixture (it may
self-label as one), while the production DDL lives in the sibling repo's
migration file. Diff the primary key and index set BEFORE trusting a
fixture-based run: a differing PK or index changes the de-duplication / coverage
judgment the case asserts, even though the fixture run goes green.

## Locate WHERE the property is enforced before designing a read-only check

A read-only check works only when enforcement leaves a mark in shared state.
Find the enforcement site first: a property enforced in a PROCESS-LOCAL or
EPHEMERAL store — a per-process temporary SQLite spool, an in-memory
dedup/conflict table — is never written to the database, so no query can show
it. The deployment-tier evidence then reduces to its CONSEQUENCES (a
single-coverage-per-range invariant, one output row per identity) or to a
controlled injection. Do not hunt for a durable marker that does not exist, and
do not read its absence as a missing assertion.

## Negative-evidence deployment checks

A property that must HOLD on the live path is verified with no injection when
the schema carries its own marker: conflict/blocked columns (`dispatch_blocked`,
`state_blocked`, a terminal coverage status) non-null somewhere in production
prove the conflict path actually fired; absent across a large recent sample, the
property holds. Read-only, no shared-environment write. Check this FIRST: if
the durable column already carries an instance, no injection is needed.

- A blocked-column instance carrying a DIFFERENT error code than the case
  asserts (e.g. a time-order violation where the case expects a conflict)
  proves the durable-block MECHANISM fires in production but NOT the specific
  branch — record mechanism-verified, branch-unproven, and escalate to
  injection for the branch instead of calling the branch passed.
- Sizing the negative check: count the durable instances over the WHOLE table
  when it is small (control tables are), rather than only a recent window — a
  window-limited count can miss the one instance that already exists.
- An ABSENCE invariant (nothing was duplicated / migrated / re-cut) is only
  meaningful in a sample where the TRIGGERING condition is PRESENT. Count the
  trigger first, then the invariant, in the SAME window: prove a window carries
  source re-deliveries (physical duplicate identity groups) and THEN show the
  committed outputs are still single and unclaimed-by-two. A clean zero in a
  window where the trigger never occurred proves nothing yet reads as a pass —
  pick the window for the trigger, not for convenience, and report the trigger
  count beside the invariant.

## Plan-level (data-layer) assertions: EXPLAIN A/B on the DEPLOYED database

A case whose assertion is a query-PLAN property (partition pruning, index scan
instead of full scan) is proved read-only with `EXPLAIN` against the DEPLOYED
database and its version — a plan property is version-dependent, and the code's
own comment may name the version the enabling predicate exists for.

- Pull the REAL statement shape out of the code path (the SQL plus the
  predicate the code renders for it), not a paraphrase of it.
- A/B it: `EXPLAIN` with the enabling predicate, then with it removed (`TRUE`),
  and COUNT the partitions/relations each plan touches (regex the partition names
  out of the plan text, and check for `Seq Scan on <parent>`). The delta IS the
  evidence: predicate present -> only the partitions under the bound; removed ->
  every partition.
- `EXPLAIN` without `ANALYZE` plans but does not write — safe read-only.
- PITFALL — the probe's data SHAPE must exercise the branch: a SINGLE-row
  `VALUES` lets the planner prune from the EQUALITY on the partition key alone,
  so the run with and without the range predicate both touch one partition and
  the A/B proves nothing. Use a multi-row `VALUES` spanning several partitions so
  the join cannot prune by itself — that is exactly the shape the predicate was
  added for.

## Data-layer cases with no live run: execute the production SQL on a throwaway cluster

When the deployed pipeline physically cannot run a batch (its own metadata
tables absent, the partitioned source empty), the data-layer tier is still
provable — run the RELEASE BRANCH's verbatim statements, not a paraphrase, and
label the tier (`passed（SQL/代码级 …）`) with the env gap as a finding.

- Take the SQL and the parameter helper from the branch the acceptance is based
  on (the case's own 代码证据 / risk row names the commit). Reproduce the
  helper's arithmetic in one function (`lower = process_start - lookback`) so the
  probe binds the same values the pipeline would. A pipeline/orchestrator image
  often ships its block code OBFUSCATED (a wrapper module importing a compiled
  `dist/` package): `cat` yields a loader stub, so read the readable `src/`
  module and the `.sql` beside it at the same commit instead of hunting inside
  the container — and prefer the repo's own test for that SQL as the semantics
  oracle when it exists.
- psycopg2 binds `%(name)s`, so the production statement runs unchanged; the
  placeholders the pipeline renders as quoted strings (`'%(t)s'::timestamp`)
  also accept an unquoted `%(t)s::timestamp`.
- `initdb -A trust` makes the SUPERUSER THE OS USER, not `postgres` — connecting
  as `postgres` fails with `role "postgres" does not exist`. Connect with
  `getpass.getuser()` (or pass `-U`), and start with
  `pg_ctl -o "-p <free-port> -h 127.0.0.1 -k <dir>"`.
- Place rows so EACH one fails EXACTLY ONE predicate: the row exactly at the
  floor proves the predicate is inclusive (`>=`), a row 1 µs outside it proves
  the floor is live, and a row that only violates the progress predicate
  (`lastprocess > OFFSET`) separates the two conditions. Assert the selected id
  SET and the count statement's `selectedrecord` agree — when they disagree, the
  row-selection query is missing a predicate the count CTE has.
- A NEGATIVE CONTROL is mandatory for any "computed from X, not from Y" claim:
  recompute with the alternative base (batch start → wall clock) and show the
  target row DISAPPEARS. Without the swap, the claim and "the row happened to be
  in both windows" are indistinguishable.
- A timezone-independence claim is a TWO-INSTANCE + MUTATION proof: the same
  migration on a UTC server and on an `Asia/Shanghai` server must produce
  IDENTICAL bounds, and deleting the script's `SET LOCAL TIME ZONE 'UTC'` must
  shift the window by the offset. Compare the window's offset relative to
  `now() AT TIME ZONE 'UTC'` — 15-minute alignment survives a whole-hour shift,
  so "all bounds are on the quarter hour" cannot detect the leak.
- A migration/scheduler that recreates its own objects gives a clean restore:
  drop ONE EMPTY future partition, prove a single multi-row INSERT (the writer's
  batch statement shape) inserts ZERO rows — including the row whose partition
  still existed, which is the statement-atomicity claim behind "the whole batch
  rolls back" — then run the REAL maintenance function in a UTC session and
  retry the same statement. The partition coming back at the same bounds and both
  rows landing is the "maintenance repairs it, retry succeeds" half.
- Skip the live-batch half only with the gap written down (missing tables, empty
  source, stale image); never present a throwaway-cluster pass as the deployment
  tier.

## Forcing a durable negative path by minimal, revertible injection

When read-only cannot produce the instance, a data-level injection into
DESIGNATED TEST DATA is the deployment-tier evidence. This is a
shared-environment write: confirmation-gated, and only into data the user names
as disposable (ask — they will name the test asset/plant; never pick a
production asset yourself).

1. Find the enforcement trigger shape in code first, and inject where the
   failure is CREATED. For a conflict raised while READING (a boundary/position
   read comparing two facts at one source position), the row must sit AFTER the
   reader's cursor — an already-consumed position is never re-read and the
   injection silently does nothing.
2. Re-read that cursor immediately before inserting (it advances continuously).
   Race rule: if the cursor has already passed your chosen position, re-target;
   do not trust a position captured minutes earlier.
3. Minimal write = ONE row CLONED from a real row at that position, changing
   ONLY the content field the conflict compares, with a SENTINEL primary-key id
   (`990000000001`-style) so cleanup is unambiguous. Keep the partition-key
   column identical to the source row so it lands in an existing partition.
4. Poll the durable column AND the cursor/version until the block appears or the
   budget expires; capture the full durable payload (error code, detail string,
   message id, frozen cursor) as the evidence.
5. Revert is TWO parts: delete the sentinel row AND clear the durable block
   column. Then VERIFY RECOVERY — the cursor/version must resume advancing past
   the previously-conflicting position. An unrestored durable block leaves the
   asset parked; recovery is part of the case, never optional cleanup.

- `SET statement_timeout` on every probe query; this is a large shared database.
- Under `SELECT DISTINCT`, ORDER BY may reference only select-list entries —
  order by ordinal (`ORDER BY 2 DESC`) or the statement is rejected; `DISTINCT`
  over a wide column also forces a full scan, so pair it with the narrow-window
  rule above.

## Verify an INPUT-side property by driving the deployed consumer through its own queue

Output-side checks (query the DB) cannot judge a case about how the consumer
HANDLES ITS INPUT — per-message isolation, retention drop, malformed-payload
handling. Drive the deployed consumer instead: produce a crafted message to the
topic it already subscribes to.

Find a driver before assuming there is none — a CO-LOCATED STAGING TWIN:
- When the delivery target's own deployment is unreachable (a cloud host whose
  SSH drops during key exchange), look for a complete deployment of the SAME
  images wired to its own DB and MQ. Confirm it is a real, configured
  deployment before using it: its logged image tag should equal the acceptance
  revision and its ConfigMap should carry the feature's config keys; read its
  Deployment env / ConfigMap / Secret for the DB DSN and MQ endpoints.
- A fully-configured staging twin is a valid input-side driver with ZERO
  production impact — prefer it to writing the production path. Its own DB is
  the assertion target.

Topology discovery (in-cluster RocketMQ):
```bash
kubectl get pods -n <mq-ns>                       # broker / nameserver pod names
# mqadmin lives inside the broker image — locate it, then list topics AND groups
kubectl exec -n <mq-ns> <broker> -- sh -c 'D=$(dirname $(find / -maxdepth 5 -name mqadmin | head -1)); cd $D/.. && sh bin/mqadmin topicList  -n <nameserver>:9876'
kubectl exec -n <mq-ns> <broker> -- sh -c '... mqadmin consumerProgress -n <nameserver>:9876'
```
The raw-input topic and the consumer group both appear (the group is typically
the topic prefix plus the component role) — confirm the group exists before
producing, or the message is consumed by nobody.

Producing from inside the cluster:
- Run the producer IN a pod (the consumer pod works) so nameserver DNS resolves.
- The consumer's fat jar usually CONTAINS the MQ client and its deps
  (`jar tf <bundled>.jar | grep <ClientClass>` to confirm) — no classpath
  assembly: compile locally against a matching client jar, `kubectl cp` the
  class files (including any `Outer$1.class` anonymous-class file), and run
  `java -cp <pod-bundled>.jar:/tmp Producer`.
- Compile with the workstation JDK; the class version only has to RUN on the
  pod's JVM (older bytecode runs on a newer JVM).
- Keep the remote command SHORT and quote-free: a one-shot `sshpass -e ssh
  <host> '…nested quotes or a heredoc…'` can fail with a spurious `Permission
  denied (publickey,password)` although the very same credentials succeed on the
  next simple call. Write the helper locally, `scp` it up, and run it in small
  single-purpose steps — fighting chained quoting costs more turns than the
  extra hop, and it makes every retry look like a credentials problem.
  Treat that `Permission denied (publickey,password)` as TRANSIENT: the same
  credentials succeed on the next call. Wrap the call in a small python retry
  loop (`subprocess.run([...], capture_output=True)` × 6 with `sleep 6`) and
  probe `echo SSH_OK` first when a session has gone quiet for a while; a
  hand-typed shell retry that fails twice reads as "wrong password" and sends
  you hunting credentials that are fine.

Craft the payload from REAL configuration, never from invention:
- Read the consumer's PARSER to learn the required payload schema and which MQ
  user properties become headers it requires (a missing header is a header
  rejection, not the branch under test).
- Build the valid message from a REAL config row (e.g. one mapping row): re-use
  its exact addressing fields so it matches and stages a row. Derive any packed
  encoding from the parser or a real column — a date-ish field is often a
  decimal int whose HEX digits are a BCD date, so a decimal slip silently yields
  an invalid date (`Cannot parse ... dayOfMonth`), not the case under test.

A rejection verdict needs a POSITIVE CONTROL:
- Pin both halves to the SAME queue (`MessageQueueSelector` -> `queues.get(0)`)
  so they land in one batch.
- The malformed half must be rejected with the isolation log line; the valid
  half MUST SUCCEED — the consumer logs the insert count and the row appears in
  the DB. If the valid message ALSO fails, nothing about isolation is proven:
  debug the encoding/headers and re-send. Only a run where the good half lands
  and the bad half is isolated is a pass.
- Delete the staging rows afterwards; a staging twin is still shared state.

Driving a dispatched WORKER (a role that processes work it was TOLD about,
rather than consuming a stream) adds a PRE-FLIGHT the input-handler case lacks —
check these before producing, or the trigger is accepted and then rejected:
- The worker's dispatcher usually refuses an entity with no durable progress.
  Read the enforcement in code and the live flag (`auto_bootstrap_empty` off ⇒
  `CONFIG_MISSING: verified bootstrap anchor required`), then pick a target whose
  durable row ALREADY carries a cursor/registration; a fleet where only some rows
  are bootstrapped means picking the wrong row silently exercises nothing.
- Produce to the role's OWN logical topic — the physical name is
  `prefix + '-' + logical` with `.`→`-` (as are the consumer groups) — and
  re-derive any SELF-REFERENTIAL id in the trigger with the pipeline's own
  identity helper: a notification validated as `id == stable_id(kind, …)` is
  rejected outright if the id is guessed rather than recomputed.
- Read the role→topic SUBSCRIPTION MAP in the topology/routing module BEFORE
  producing. A notification topic (`<…>-ready`) is consumed by the DISPATCHER
  role; the work role consumes its own `<role>-scan` TASK topic instead.
  Producing the notification to the topic named after the component you want to
  drive is accepted, gets consumed, and never reaches that component — several
  rounds were spent reading a worker's empty log before this map was checked.
- Judge a hop by the DOWNSTREAM consumer's evidence (its log, its topic, its
  own DB), never by the producer's summary counter: a runtime role whose
  outcome object is constructed EMPTY logs `outcome=COMPLETED units=0` for every
  message whether or not it dispatched anything. That constant is uninformative,
  not a negative result — do not conclude "nothing was dispatched" from it.
- Build the crafted TASK with the project's OWN message classes rather than
  hand-writing JSON: their constructor invariants are a free pre-flight. An
  invariant like `window must advance` raised by `Task(lower=<stored cursor>,
  upper=<injected row>)` proves the injection sits AT or BEHIND the
  continuously-advancing cursor before anything is published — exactly the case
  where the dispatcher accepts the trigger, finds no new boundary, and
  dispatches nothing.
- A dispatcher that DID release a window ADVANCES its cursor as a side effect,
  so the SAME injected boundary is invisible on a second drive: re-read the live
  `…dispatch_cursor` (its `ucounter` moves to the boundary just released) and
  place the next synthetic cycle ABOVE it, or the re-trigger is accepted and
  produces nothing. The release probe is also stricter than "a STOP exists":
  it needs the source counters between the previous boundary and the candidate
  STOP to be COMPLETE (`count(distinct ucounter) == upper-lower`), so a
  synthetic stream with counter gaps is never released — it takes the wait path
  and only annotates the STOP row's control metadata (`waits.deadline`,
  `delay_seconds`). Inject a CONTIGUOUS counter run from the cursor to the STOP.
- When the dispatcher's release logic will not cooperate, drive the worker
  DIRECTLY: build its own `<role>-scan` TASK from the project's message classes
  and publish it to the role's own scan topic. Construct one `Boundary` object
  per edge and REUSE that same object as the previous window's `upper` and the
  next window's `lower` — the constructor rejects non-adjacent windows
  (`windows must be adjacent and ordered`) — and building via the classes makes
  `.wire()` self-derive every window/task id, which the parser re-derives and
  rejects if hand-written. This bypasses the dispatcher entirely; the worker's
  own assignment/ownership check is the remaining gate, and a worker that
  processes the scan at all proves it passed it.
- A worker BUDGET/continuation behavior (per-pass time OR unit cap) is proved
  deterministically without making the job slow: both triggers — `completed >=
  max_cycles` and `elapsed >= pass_ms` — return the same continuation outcome,
  so publish a scan whose window count EXCEEDS `max_cycles` and read the worker
  log for `outcome=BUDGET_EXHAUSTED units=<n>` re-driven on the SHORT
  `continue_ms` delay. That short-delay re-drive with units advancing IS the
  "current atomic unit completes and the task continues, not cancelled"
  assertion; a hard-budget failure instead logs `retained for retry
  reason=RESOURCE_EXHAUSTED` on the increasing jittered backoff. Take the exact
  knobs (`memory_bytes`, `pass_ms`, `max_cycles`, `continue_ms`) from the
  worker's own startup `effective configuration` line, and take its configured
  `table=` from there too — the output table may be the SAME table as the
  source, so aim any "no partial output" / "no extra fake artifact" count at
  that configured table and exclude pre-existing rows by id/ucounter range (it
  can already hold tens of millions).
- A drive whose probe tool prints no success line may simply not have RUN: a
  producer class staged inside a pod's `/tmp` is destroyed by a pod restart or a
  `/tmp` cleanup, and the `kubectl exec` fails while the caller reads downstream
  silence as "the consumer did nothing". Assert the tool's own success marker
  (`SENT <topic>`) before interpreting anything downstream, and re-stage the
  class whenever the pod or its `/tmp` was touched.
- An AT-LEAST-ONCE / idempotency assertion is proved on the live worker with NO
  new injection: publish the SAME task a second time and do NOT reset the
  cursor. The first drive advances the cursor (`units>0`); the second is a no-op
  (`outcome=COMPLETED units=0`, short time, cursor and version unchanged, no
  duplicate output row) — that pair IS "no message skipped, duplicates absorbed
  downstream". Read the cursor between the two drives: a reset cursor is what
  makes the second delivery look like new work and turns the probe into a
  false negative.

## Change tiers: a config mutation is NOT a data-row injection

Rank the shared-environment change before asking, and get the TIER's own
go-ahead — authorization for a lower tier is never authorization for a higher
one:

1. read-only (queries, logs, deploying no artifact) — the default first move.
2. ONE data row in data the user named as disposable (the injection section
   above).
3. a CONFIG/deployment mutation: a mapping/config table the deployment actively
   READS (changing what it matches for every consumer), or a ConfigMap value
   plus a component restart. Heaviest tier: it alters shared behavior and the
   restart interrupts a shared component.

For tier 3, stage the exact commands, state the blast radius and the revert,
and wait. "Set the retention window to 0 and restart the consumer" and "add an
ambiguous mapping row" are tier 3 even though each is a one-line change.

### Tier-3 probes: predict the failure mode before you fire

A config mutation changes the branch the consumer takes, but the probe input
still has to survive the rest of the path. Choose an input that COMMITS:
- An expired-`datetime` row is the natural probe for a retention-off change, but
  the target table's partitions may not reach that far back — the row passes the
  (now disabled) filter and then fails the INSERT with `no partition of relation
  … found for row`. The consumer retains the batch and retries forever, wedging
  that queue. An "expired AND still partitioned" timestamp exists only while the
  OLDEST ATTACHED partition starts after the age cutoff — read that bound
  against the cutoff BEFORE designing the probe (query the attached partitions'
  lower bounds, not just the table). When the table's partition-retention window
  is about the same length as the age threshold, that band is under one
  partition interval wide and the maintenance job keeps DETACHING the oldest
  partition as time passes (the attached-partition count visibly shrinks and an
  earlier-sampled bound is already gone), so the band can close mid-task and a
  timestamp that looked usable a few minutes ago now has no partition. In that
  case the branch is only showable at the FILTER stage (the row passes the
  disabled filter and reaches the INSERT) — record it that way, with the
  partition-vs-threshold windows as the reason the insert half is unconstructible
  in this environment; do not keep re-trying timestamps against a closing band.
- After reverting the config and restarting, WATCH the queue drain: absence of
  new errors is not proof; the previously-stuck batch must now be filtered or
  committed, and the log should show the normal path again (`INPUT_EXPIRED …`
  with the config back on).

### Reverting the mutation

- Re-read the live object first. A `kubectl replace -f` from a manifest captured
  before your own earlier edit fails: `the object has been modified; please
  apply your changes to the latest version`. Build a MERGE patch for the single
  key instead and apply it:
  `kubectl patch cm <name> -n <ns> --type=merge --patch-file /tmp/patch.json`.
- Keep the ORIGINAL object as the revert source (a backup captured before the
  first mutation), and have the revert path write it back UNCHANGED. A revert
  helper that is built by string-replacing in its own backup can carry an
  inverted assertion and silently write nothing — print the value it wrote and
  confirm it with a read of the live object.
- The restart is part of the revert: the component only re-reads its config at
  startup.
- Match the object's KEY SHAPE before patching: sibling components in one
  namespace carry their settings differently — one ConfigMap with FLAT
  per-setting keys (`<PREFIX>_<SETTING>` as its own `data` key), another with a
  single `<name>.properties` BLOB under one key. A patcher/reverter built for the
  other shape reads back an empty string, its regex matches nothing, and it exits
  without writing while the caller logs success. Dump the live `data` key list
  first (`-o json | .data | keys`) and patch the key that actually exists.
- When the ConfigMap feeds SEVERAL roles in the namespace, restart ONLY the
  Deployment that must see the change, and confirm the value INSIDE the new pod
  (`kubectl exec … printenv <KEY>`), not by re-reading the ConfigMap: env is
  injected at pod creation, so un-restarted sibling roles keep the old value and
  the blast radius stays one component.

### Sanity-check the server you reached

Before trusting a row count or a "row is missing" conclusion, prove which
server the query hit: `SELECT inet_server_addr(), current_database(), version()`.
In one namespace a NodePort service (a writable HA endpoint) and a headless
"primary" service can front different instances — writes through one are
invisible to a reader on the other, which looks exactly like a failed
injection. Log the server address alongside every probe result.

### An owned config table can revert your injection

A mapping/config table the deployment reads may be regenerated by a scheduled
job (look for CronJobs in the operator/`*-cronjob` namespace before injecting).
A row inserted into such a table can be purged before the reader's next refresh
interval, so the injection is invisible and the guard still reports
unexercised. Check the job's schedule against the reader's refresh period, and
record the tier-3 route as unobtainable when the table is owned — do not keep
re-injecting against a purge loop.

## Verdicting a defensive guard that no real data ever triggers

A guard branch (ambiguity rejection, forbidden-config rejection, duplicate-key
skip) whose trigger does not occur in real data cannot be shown by a read-only
check, and its only trigger is a tier-3 config mutation.

- Check the live data AND the co-located staging twin before concluding the
  branch is unexercised. Zero instances in BOTH is the expected steady state of
  a guard — it is not a missing assertion and not a coverage gap.
- Do NOT silently pass the branch and do NOT fail the case. Record: the branch
  is verified against the DEPLOYED ARTIFACT's code path; its deployment-tier
  instance is unobtainable without a config mutation; the verdict is `partial`
  with that boundary written down, and the tier-3 mutation offered as an
  explicit option the user can authorize.
- When the guard is log-only (no metric for it), say so as a `risk_derived`
  observation item — a log-only guard is a finding to record, not a defect to
  file.
- Check the mapping table's own CONSTRAINTS before designing the trigger: a
  guard whose trigger shape is two rows that a UNIQUE constraint forbids (an
  ambiguity needing the same key/bit twice) is unconstructible by DESIGN, not
  merely unexercised — the DB rejects the second row and the injection fails as a
  `UniqueViolation`, not as a silent no-op. Read `pg_constraint`/the migration
  DDL first; a trigger shape the schema makes impossible is a stronger, cleaner
  reason to record the branch as code-path-only than "the purge job ate it".

## Driving a STATEFUL role: the persisted state columns ARE the assertion surface

A role that maintains a durable state machine (a pending group with per-mode
open entries, a finalized watermark, a blocked column) leaves the whole verdict
in its progress row. Read that row as ONE TUPLE — its own input cursor (a
stateful role reads from its OWN cursor, e.g. `state_input_cursor`, not the
dispatcher's `dispatch_cursor`), the pending group, the open-by-mode map, the
finalized time, the blocked column — before and after every drive.

- Drive in STAGES, one window per stage, re-reading the cursor between them.
  The role MERGES adjacent ready windows into a single atomic commit, so one
  batched multi-window drive collapses the intermediate states and only the
  FINAL state is observable — the "did not seal early" half of the assertion
  lives in an intermediate state and needs its own stage.
- Sealing is DATA-triggered, not time-triggered: a group closes when an
  observation with a STRICTLY LATER timestamp arrives. Stage it so the
  same-timestamp duplicate lands first (no seal; the modes merge into ONE group
  with both retained) and the later-timestamp observation lands in the NEXT
  stage (seal fires; the finalized watermark moves to the old group's time).
- A mode's END writes back onto that mode's ORIGINAL observation row — a
  duration plus a status field — which is the observable "the old pending group
  was applied". That write-back is the positive control for the seal; without it
  the seal is unproven even if the watermark moved.
- The worker's OWN completeness check may be a NO-OP (always true) even though
  the DISPATCHER's release probe demands counter contiguity. Read the worker's
  check rather than carrying the dispatcher's requirement into a directly
  published worker task; conversely do not assume a rejection came from
  placement when the check is a no-op.
- Read the role's OWN eligibility query before choosing test VALUES, not just
  its state machine: a mode/enum the enablement query FILTERS OUT by name is
  accepted in the injected row but persisted into an EMPTY open map — which
  reads exactly like "the state never opened" and sends you hunting a
  non-existent bug. Dump the admitted set with the role's own predicate (usually
  a small `SELECT DISTINCT name … WHERE … AND <flag> & <bit> = <bit>` in the
  config/repository module) and build every observation row from that set.
- A window whose two edges span an epoch/version change carries the injected
  FALLBACK QUALITY marker into the persisted state — assert it on the persisted
  group's open entry, not on a log line.

Restart-recovery: restart the role's Deployment, then drive a NEW observation
above the cursor. The group persisted BEFORE the restart must seal in the run
after it. The database holds the state, so the restart is what proves the new
pod reads and continues from it; a restart alone (no follow-up drive) proves
nothing.

A block that keeps re-driving with an unmoved cursor is often BY DESIGN:

- Read the recovery guard before calling it a defect. A guard of the form
  `blocked and not expired -> no recovery` deliberately holds the durable block
  until the failed window falls out of retention, so the repeated
  recovery-outcome retries with an unmoved cursor are the EXPECTED behavior, not
  a stuck consumer. Say so explicitly in the record; a reader who does not know
  the guard will file it as a bug.
- Demonstrate the "recovers from a consistent state" clause the operator's way:
  clear the block column, re-drive the same window, and assert the cursor
  advances past the failed boundary with the state tuple moved forward and no
  partial application.
- Do not silently pass a branch that stays blocked; record the durable-block
  mechanism plus the terminal message that was emitted, and state the unblock
  path is operator-driven by design.

Rollback proof for a REJECTED window: assert the persisted cursor did NOT
advance to the injected boundary AND every other persisted state column is
unchanged from the pre-fault baseline. A rejection raised before any write
leaves nothing to differentiate — the durable-state comparison IS the
"output / open / pending / cursor rolled back together" evidence; pair it with a
zero output-row count in the role's configured `table=`.

Reset discipline: these columns are part of the environment you changed.
Capture the pre-test tuple and restore it (cursor back to its original boundary,
pending/open/finalized/blocked to their original values, and the CAS/version
counter — an import or apply path increments it, so leaving it bumped is a
visible diff) alongside deleting the sentinel rows — nulling them blindly is not
a restore, and a durable block left behind parks that asset. After restoring,
verify the whole tuple with a read AND confirm no residue: no rows outside the
injected id range, no advisory locks (`pg_locks`), no leftover connections from
a one-shot CLI (`pg_stat_activity` by `application_name`), no temp tables.

A one-shot import/cutover CLI is judged by its COMMITTED EFFECT, not its exit
status: it can print its success line and then hang forever on a broker/MQ
client's non-daemon threads. Check the database (cursors/state/imported rows)
and the process table (`/proc/*/cmdline`) instead of waiting out the timeout,
then kill the hung process and record the hang as a numbered finding.

## Driving a DISPATCHER role: verdict the RELEASE DECISION, not a payload

A dispatcher (segmenter) role decides whether a window is COMPLETE and either
releases it (publishing the worker's task) or holds it until a persisted
deadline. Its input is the role's own NOTIFICATION contract, produced to the
`<…>-ready` topic with the project's message classes and an id re-derived by the
pipeline's own identity helper.

- The decision is a LABELLED COUNTER on the role's metrics port
  (`…_stop_releases_total{decision="mc_complete"|"deadline_fallback"}`), not a log
  line. Scrape `/metrics` from INSIDE the pod: the image often ships no
  `curl`/`wget`, but its own python (the launcher the entrypoint uses) can
  `urllib.request.urlopen("http://localhost:<port>/metrics")`. Stage the tiny
  helper with `kubectl cp` — which takes a POD name, unlike `kubectl exec`, which
  also accepts `deploy/<name>` — and exec it with the pattern as an argument.
- The counter is PER-REPLICA: read EVERY pod of the role before and after the
  drive and report the DELTA with the pod name — two replicas can each hold one
  of the two labels from earlier traffic, so a raw value means nothing.
- Pair the metric delta with the persisted CURSOR: released ⇒ the dispatcher's
  cursor advances to the released boundary and its CAS version increments; held ⇒
  both unchanged.
- Prove the WAIT branch as a TWO-POINT observation, never one look: shortly
  after the drive the cursor is unmoved, no counter delta, and the boundary's
  control metadata has gained `waits.<config>={delay_seconds, deadline,
  recheck_at}` with `deadline = boundary_first_seen + delay_seconds`; read AGAIN
  after that deadline — only then does the same window release, with the
  `deadline_fallback` label +1 and `recheck_at` converged onto the deadline.
  A single unmoved reading also matches "the trigger never arrived".
- The completion gate counts by a COARSER key than the worker's work predicate —
  distinct source counters over the shared prefix and epoch, inside a time window
  of `[min(lower.dwdatetime, upper.dwdatetime), max(…)]`. To construct "the
  coarse stream is complete but this entity's own mapping skips counters",
  populate the counter run with rows owned by ANOTHER entity on the same prefix
  and a tag TYPE that sits OUTSIDE the downstream worker's fact predicate: the
  gate is satisfied while the worker finds no work to compute.
- The gate's TIME window is part of the assertion: a counter whose row carries a
  `dwdatetime` outside the two boundary times does NOT count. Prove it by
  counting the same interval WITH and WITHOUT the time predicate (they differ by
  exactly the out-of-window row) and by calling the deployed-version gate
  function directly with the same boundary objects.

## Reading persisted jsonb state, and judging a SOFT-budget probe

- A jsonb state column can hold JSON `null`, which is NOT SQL NULL:
  `col IS NOT NULL` is TRUE, so a boolean "is there a pending group?" test reads
  as yes when there is none. Read `col::text` (it prints `null`) or test
  `col IS NULL` against the representation the WRITER's save path produces —
  derive it from the save code, do not assume SQL NULL.
- A probe that finds its ANCHOR row by `id AND dwdatetime` matches only when the
  boundary object's datetime equals the stored value. The stored column is
  usually `timestamp` (naive) while the boundary carries aware-UTC, so build BOTH
  the injected row and the boundary from the SAME aware-UTC datetime and confirm
  the session timezone is UTC. A naive-string row against an aware boundary makes
  the lookup find nothing and the probe degrade to "no evidence" (a silent None)
  instead of raising — a false negative that reads as "the mechanism never
  fired", and one that also lets an unrelated drive look correct.
- A probe with a SOFT time budget answers "no evidence" when its first query runs
  cold (defaults in the low hundreds of ms are enough to plan a scan on a huge
  table). A single cold `None` is NOT evidence of absence: re-run with a larger
  budget to separate "genuinely absent" from "budget exhausted". When a miss is
  unobservable (no metric for the probe path), record it as an observability
  observation rather than a defect — the documented design is to fall back to the
  slower path, not to fail.

## Classifying what a drive turns up

- A coarse-gate release can hand the worker a unit the BUSINESS layer rejects as
  invalid; that failure is often the DESIGNED fail-closed path. Cite the RAISING
  site (the validation that raised) AND the HANDLER (the code turning it into a
  terminal receipt / coverage status) before writing it up — and then write it
  up anyway. Being deliberate does not demote it: the COARSE-GATE limitation it
  exposes (the release is judged on the coarser stream, so this entity's own
  facts can arrive after its range was already terminally closed, and late facts
  are never recomputed) is a durable RESULT-GAP defect candidate and gets its
  own numbered finding, because what the code does deliberately is exactly what
  an operator cannot recover from.
- Severity a suspected defect by its CONSEQUENCE, not by whether the code path is
  deliberate or the residual risk is written down somewhere: a documented
  trade-off whose failure mode silently and permanently mis-marks a range (no
  metric, no alert, no recompute path) is a data-integrity finding to file, not
  a footnote on the risk row. Record EVERY suspected defect as a numbered
  `FINDING-###` immediately — severity, durable mechanism, trigger,
  reproduced-vs-constructed, and the open question the developer must rule on —
  and only then offer to file it (filing is a confirmation-gated remote write).
  Keep the unnumbered "observation" label only for items with no defect-shaped
  consequence at all (a cosmetic representation detail).
- When an existing data-factory tool was not used and the user asks why, answer
  with the LAYER the tool drives (its queue/table) against the layer the
  assertion lives at, name the cases where it IS the right instrument
  (end-to-end and volume), and say the tool is fine — the case's assertion is at
  a different layer. Silence reads as not knowing the tool exists.
- When a case's own assertion WORDING contradicts the implementation's
  semantics, correct the case text (assertion and 备注) with the user's go-ahead
  rather than only noting the discrepancy downstream: the case is the contract a
  future reader trusts. State the semantics precisely — which persisted field
  holds which value — and keep the evidence for the corrected wording.

## Ontology / ETL instantiation coverage: label-for-label against the source tables

An "auto-instantiation ran and covered the required entities" case is verified by
CROSS-TABULATING the target store against the source store, not by reading the
init container's exit code and a success line.

1. Read the source DB from the host that can reach it, with credentials taken
   from the deployment's OWN Secret — the app container often carries only the
   OTHER store's variables, so "no PG\_\* in `env`" does not mean unconfigured:

```bash
kubectl -n <ns> get secret <release>-secrets -o jsonpath='{.data.POSTGRES_HOST}' | base64 -d   # …_PORT/_DB/_USER/_PASSWORD
# export them as PG* on the bastion (it has psql, the app image usually does not),
# print only lengths: echo "host_len user_len=${#PGUSER} pwd_len=${#PGPASSWORD}"
psql -A -t -F'|' -c "select table_schema, table_name from information_schema.tables \
  where table_schema not in ('pg_catalog','information_schema','pg_toast') order by 1,2"
```

2. Read the target store's label universe and per-label counts. In-cluster Neo4j
   authenticates from its own `NEO4J_AUTH` (`user/password`) without any secret
   download:

```bash
kubectl -n <ns> exec <neo4j-pod> -- sh -c 'U="${NEO4J_AUTH%%/*}"; P="${NEO4J_AUTH#*/}"; \
  cypher-shell -u "$U" -p "$P" --format plain "MATCH (n) RETURN labels(n)[0], count(*) ORDER BY 2 DESC"'
kubectl -n <ns> exec <neo4j-pod> -- sh -c '… cypher-shell … "CALL db.labels()"'   # full universe, not just the top rows
```

3. Then cross-tabulate, and use the TREE SUM as the strongest single check: the
   hierarchy labels must add up to the tree table's row count
   (`Plant + Area + Line + Station + Asset + Group == article`). Other pairs are
   one-to-one (`tag → Action`, `schedule_event → Shift`, `installation →
   InstallationBase`). Equality on every pair is the proof the ETL covered the
   whole source; a label count that is a strict subset of its table means rows
   were dropped.

4. Enumerate source tables that NO binding references and judge them against the
   REQUIREMENT, not against intuition. Read the binding/config file's table and
   class lists first — it usually states the split explicitly:

- Classes the binding marks as materialisable map 1:1 to store labels.
- Concept classes marked `instantiable: false` legitimately have NO labels —
  their absence is the design, so never score it as a failure.
- A table WITH rows that no binding reads is the real gap shape. Record it as a
  requirement-wording question: the case wording may demand "instantiate table X"
  while the design deliberately routes that concept through another store (a
  named query over the event table). Write both readings — "需求口径要求实例化 / 本体设计
  改为另一来源" — and hand the choice to the product owner; do not file it as a
  code defect, and do not silently pass it either.

5. Keep the init-container evidence beside the cross-tabulation: `initContainerStatuses`
   (`terminated=Completed exit=0`, start→finish = duration), the pod ready/restart
   counters, and the ETL's own audit line (node/edge counts, `error: null`). Those
   prove the job ran; only the cross-tabulation proves WHAT it covered.
