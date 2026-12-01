# Manual case execution against a live deployment

Use when the user elects to execute test cases manually, one at a time, against
a deployed environment (typically internal hosts reached over SSH).

Execution is one-case-at-a-time by user preference: propose the next case by
number, show what it needs from the environment, and STOP for consent before
any mutating action (container stop/kill/restart, iptables, config edit) —
approval prompts time out within about a minute, and a timed-out prompt means
the command did NOT run; do not re-send the same command silently, restate it
once with the impact summary and wait. The user will answer 继续.

## Before the first case: probe the deployment

1. Load credentials for the selected Project Profile with
   `tools.environment.load_project_environment(root, project=project_id)` in
   the probe launcher. The order is process environment, project file
   `outputs/<project>/.env`, then the root `.env`. Check the SSH variables in
   `agent-next env --project <id> --group TEST_SERVER` and run
   SSH through the project's configured connection method after confirmation.

Batch several remote steps into ONE sshpass invocation where possible: rapid
successive ssh connections to the same host intermittently fail auth
(`Permission denied (publickey,password)` from sshpass despite correct
credentials) — the host throttles concurrent/rapid sessions. When it happens,
wait 20–30 s and retry the identical command; do not re-read credentials or
switch auth method.

2. Discover the deployed shape before judging any 前置条件: container names,
   image tags, start times (`docker inspect --format`), k8s namespaces if
   applicable. When picking a running pod by name, `kubectl get pods -o name`
   prints only `pod/<name>` — there is no STATUS column to grep, so
   `-o name | grep Running` matches nothing and the next `exec` fails with
   "pod must be specified"; use
   `kubectl get pods --field-selector=status.phase=Running -o name | grep <svc>`
   (add `-n <ns>`). A split-role deployment (e.g. separate ingress/egress containers)
   answers deployment-shape questions (Q-table「已上线/仅能力」) directly.
3. Read the **effective config inside the container**, not the repo copy:
   `docker exec <c> cat <path>/config.properties`. Pipe through a redaction sed
   (`s/[Pp]ass[^=]*=.*/pass=***/`) before echoing anything into a record —
   container configs routinely carry plaintext credentials.
   Editing that same file from INSIDE the container fails when it is a bind
   mount: `sed -i` errors `cannot rename …: Device or resource busy` (sed swaps
   files by rename, which a bind mount forbids), and the file stays unchanged.
   Resolve the host-side source first —
   `docker inspect --format '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{println}}{{end}}'`
   — and edit THAT path on the host (`sudo cp <cfg> <cfg>.bak` before the first
   mutation). Verify the edit took (`grep -c '^Key=' <cfg>` → 0) before restarting.
4. Runtime logs are usually rolling files, not `docker logs` (which may only
   show bootstrap): `docker exec <c> sh -c 'tail -N <dir>/service.log'`.
   When the container is in a crash/restart loop `docker exec` itself fails —
   the log directory is typically also a bind mount, so read the same file from
   its host-side source (from the Mounts output above) instead of waiting for
   the loop to break.
5. Cross-check the deployed image tag against the acceptance baseline commit.
   Divergence is not automatically a failure — verify what the two revisions
   actually differ in (`git -C <repo> diff --stat <baseline> <deployed>`) before
   touching artifact references; two branches can converge to identical
   `src/main` content with only build-file drift, which changes the baseline
   reference, not the risk semantics.

### 在容器里跑一段探针（避开引号地狱）

部署级验收常需要直接调部署版代码（导入业务 SDK、跑一条真实查询、看翻译层输出）。这类探针要穿过四层 shell——本地 Python 字符串 → ssh → 远端 sh → `kubectl exec` → 容器内解释器——每层都会剥一层引号：`python3 -c "…"` 会在第一层就 `SyntaxError`，用 `export CB=<b64>` 再在远端展开也常被吞成空输出，而且失败时往往只回空行，看着像探针没跑。

稳定做法是把代码 base64 后走 stdin 管道，只让最内层解释器看到源码：

```bash
echo <BASE64_OF_SCRIPT> | base64 -d | kubectl -n <ns> exec -i <pod> -c <ctr> -- python3 -
```

在部署上跑容器内代码作为部署级证据是被接受的（真实库 + 真实依赖）；但要先确认被测模块**在这个镜像里存在**——`ls /agent-bundle/skills/` 这类先探一下路径，路径错了同样是空输出，不要把它读成“功能不可用”。探针里打印结构化结果（列名 + 前几行 / 异常类型与原文），不要打印完整数据集与凭据。

## Judging a case against the live environment

- Map each DATA row to reality first: a row already exercised by the deployed
  configuration counts as verified (cite the log line); a row whose assumed
  topology differs from reality (e.g. case assumes a local 4.x broker, deployment
  uses a cloud 5.x endpoint) is recorded as a divergence — note it in the case
  备注 and keep the hypothetical branch for a dedicated environment.
- Before inventing an injection tool, check the user's own tool repos
  (`repositories/tools/`) for an existing data factory, and READ ITS WIRE FORMAT
  against the queue you are targeting: a packet-factory that emits JSON + AMQP
  headers matches an upstream/ingress queue, but an internal buffer queue that
  the consumer drains via `SerializationUtils.deserialize` requires the domain
  object's serialized form — a JSON message injected there is rejected BEFORE
  the assertion branch and reads as injection failure. When the formats
  genuinely do not match, tell the user why the existing tool does not fit
  before building a minimal adapter (they asked why; the format mismatch is
  the answer, not a preference).
- A quiet log after startup usually means no traffic, not a dead pipeline:
  corroborate with downstream state (database row counts, partition freshness)
  before concluding the chain is broken. The strongest traffic corroboration is
  per-15-min partition freshness with the newest partition mid-write — compare
  against `date -u` (a partition boundary equal to "now" is normal, a gap of
  several boundaries is a real outage).
- Distinguish "segment quiet" from "consumer dead" via the database, not the
  broker: `pg_stat_activity` on the target database lists live consumer
  `application_name`s (e.g. `pipeline_v2_op`, `pipeline_v2_segmenter`) — their
  presence proves which side of a dual deployment actually carries the traffic.
- A zero-traffic sibling environment (fresh k8s deployment, idle broker
  commitlog) coexisting with a live cloud path is typically a DUAL environment
  where producer config routes all traffic one way; the switch is a producer
  config change (protocol + endpoint), not residue to be cleaned. Confirm the
  intent with the user before writing either interpretation into a record, and
  record the switching mechanism in the execution topology so later cases can
  use it (switching a shared producer is confirmation-gated).
- State files inside the container (e.g. epoch/offset state) are evidence for
  recovery/idempotence assertions; read them, never edit them.
- Before restart-testing a counter/state file, identify WHICH process owns it:
  in a split-role deployment only one role allocates (e.g. the collection role
  increments the epoch; the publishing role is a read-only forwarder).
  Restarting the non-owning role and observing the value unchanged is positive
  evidence for the role-separation assertion itself — pair it with a restart of
  the owning role (value increments by exactly 1) to cover both directions.
- Crash-recovery rows (kill -9, not graceful restart) follow the same staged
  pattern with `docker kill <c>; sleep 3; sudo -n docker start <c>` —
  confirmation-gated like any restart. After recovery verify the state file
  incremented again AND that previously-written data was not rewritten:
  group the downstream rows by the generation/identity marker the gateway
  stamps (epoch column, counter prefix) and check the generations stratify
  cleanly — each generation's max timestamp must align with the restart
  moments, and no row of an older generation carries a later time. That
  three-generation time-boundary table is data-level (not log-level) proof of
  "no reuse, no rewrite"; cite the per-generation counts.
- When the live state can no longer ENTER an assertion's branch (a first-install
  path already consumed — state file initialized long ago, upgrade state set),
  cover that branch with the repo's own unit tests at the acceptance revision:
  `./gradlew test --tests "<FQCN>"` from the repo (expect a one-time Gradle
  distribution download), then parse `build/test-results/test/TEST-*.xml`
  attributes (tests/failures/errors/skipped) for the count. Cite the test
  method names matching each assertion in the case 备注 — unit-test counts plus
  a live log line for the reachable assertions is a legitimate split verdict.
- k8s broker probing (RocketMQ 4.x in-cluster): `mqadmin` subcommands differ in
  reachability — nameserver-only commands (topicList, topicRoute) work via the
  Service DNS name (`-n rocketmq-nameserver.<ns>.svc:9876`); broker-querying
  commands (topicStatus, consumerProgress) dial the broker's self-registered
  address, which is a hostPort reachable only from the node running the pod and
  often fails from elsewhere. Do not treat that failure as a broken broker.
  Traffic evidence when admin paths fail: the broker commitlog — `kubectl exec
  <broker-pod> -- sh -c 'ls -t <store>/commitlog/ | head -1'` then `stat -c
  "%y"` on the newest segment; mtime == container start time and nothing since
  means zero traffic, a climbing mtime means live writes. `kubectl logs` for a
  long-quiet consumer pod shows only the startup banner — that is normal, not
  a hang.
- Corroborating database state from the repo venv: `psycopg2` is absent and the
  venv ships without pip — `uv pip install pg8000` from the repo root, then use
  `pg8000.native.Connection` with `.env` values in a `riqor-py` heredoc.
- Timezone calibration before comparing timestamps across hops: container log
  lines, `date -u`, and the database `dwdatetime` column may each sit on a
  different offset (container UTC vs DB UTC vs local +8). Anchor every window
  comparison on ONE clock — probe `select max(dwdatetime)` right after
  recording `date -u` and derive the offset once, then reuse it for all
  bucketing. A mis-anchored window silently checks the WRONG partitions and
  reads as a data gap (all-zero "newest" partitions) that is pure timezone
  artifact. Long sessions that cross midnight also roll the partition-date
  prefix — re-derive the newest partition by listing tables, never reuse the
  name from an earlier case.

## Recording per-case verification commands

Embed the exact commands that WERE run (or are staged to run) into the executed
case's 备注 IMMEDIATELY after judging the case, before starting the next one —
this user always wants them; do not wait to be asked, and do not batch them
until the end of the session. The user may re-confirm this rule mid-session
("TC-N 执行完成后需要备注执行的命令行") — that is the same rule firing again,
not a new one; apply it and move on. Each command carries a one-line expected
observation — never invent a command that was not executed. Prefer the form the
session actually used (SSH wrapper variable, host-side bind-mount paths, the
grep pattern that matched the verdict line) so the next executor can re-run
them verbatim:

- SSH launcher and selected project ID, with credentials referenced by variable name.
- Inspect / config / log / state commands per the steps above.
- Mutating steps (config edit → container restart → observe exit behavior →
  restore config → restart again) marked 「共享环境变更，执行前需确认」 — a
  restart of a shared deployment is a confirmation-gated action; stage it, do
  not run it unprompted.
- The artifact validator's unresolved-placeholder check runs over the WHOLE
  artifact text, not just code comments: `UNRESOLVED_PLACEHOLDER_RE` in
  `tools/artifact_frontmatter.py` is
  `r"<[^>\n]+>|\bTBD\b|\b(?:REQ|TP|TC)-XXX\b"` (case-insensitive), so ANY
  angle-bracket token trips it — a `<pid>` comment placeholder and a prose stub
  like `<最近分区>`, but equally a command argument list such as
  `<ClassA, ClassB, TestC>` or a generic type `List<Foo>` written into a note.
  It surfaces as `validate_test_cases.py` → "test case artifact contains
  unresolved template placeholders". Write concrete examples (`["pid"]`),
  never angle brackets; sweep the draft before writing with
  `grep -noE "<[^>]{1,40}>" <artifact>`, and fix by rewording to `[...]` or
  parentheses — never by deleting the content.
- One confirmed-topology finding belongs in the test-points artifact, not
  scattered across case notes: a short「现网执行拓扑」section (text diagram,
  observed per-hop details, the switching mechanism for dual environments,
  which hop is the current break/stop point) makes every later case's
  environment judgment faster and keeps「权威口径以文本图为准」intact.
- Close each case's run-state loop in ONE batch before starting the next case,
  never at the end of the session: patch the case 备注, run the case validator
  (`validate_test_cases.py --case-file <cases.md>`), patch the execution-record
  rows (verdict + evidence + any boundary), run `validate_artifact.py
  --artifact-file <record> --artifact-type execution_record`, then
  `agent-next record --run-id <id> --note "<verdict summary>"` and
  `agent-next gate --project <profile> --run-id <id>`. The gate must still read
  PASSED after every case — a validator or gate failure means the case is not
  closed yet; fix and re-run rather than moving on to the next one.

## Negative / fail-fast rows against a shared deployment

- Back up the config before mutating, restart, and capture BOTH verdicts: the
  container state
  (`docker inspect --format 'status={{.State.Status}} exitCode={{.State.ExitCode}} restarts={{.RestartCount}}'
  — fail-fast shows a restart loop with exitCode 1 and a climbing restart count)
  and the ERROR line from the host-side app log (the entrypoint/logback noise in
  `docker logs` does not carry it). Then restore from the backup, restart again,
  and verify full recovery by the success log line that satisfied the positive
  row — the restore is part of the case, never optional cleanup.
- Two negative DATA rows that the code funnels into ONE validation branch can
  share evidence: confirm the branch with `git show <rev>:<path> | grep -n`
  (e.g. missing endpoints and missing topic checked in a single `if` with one
  message + `System.exit(1)`), live-test one row, and cite the code path for
  the other in the case 备注.
- A partial PASS from code-path plus live evidence is a legitimate verdict when
  one assertion branch has no environment: verify the branchable behavior in
  code (`git show <rev>:<path>` at the exact lines), cite a live log line that
  already demonstrates the shared semantics (a message key format observed in a
  failure line is the same format the assertion targets), and record the missing
  branch as an environment gap — do not force the whole case to skipped.
- State files read BEFORE and AFTER a restart are positive evidence for
  non-mutation assertions ("role X never increments counter Y"): unchanged
  across the restart = verified; a changed value is a finding, not noise.

## Zero-cost verdicts from the running deployment

Some cases assert properties a split deployment exhibits continuously (log
files separated per role, entrypoint argument routing, port ownership). Judge
them from the already-running system without injecting anything: list the
shared log mount, tail each role's file for role-specific component lines, and
cross-grep each file for the OTHER role's component names — filtering out
shared startup noise first (both processes print the same config summary;
those lines are not cross-contamination, and an unfiltered grep looks like a
false positive). Reuse an earlier case's restart as the single-service restart
evidence: one stop/restart scenario legitimately serves two cases (role
separation + outage no-loss) — record the shared-evidence verdict in both
rows. For argument-validation fail-fast rows, probe with a one-shot
`docker run --rm` of the same image and the bind-mounted config; an invalid
argument must exit immediately with a readable message, and `--rm` leaves no
residue on the shared host. Confirm the exit code path in code (`System.exit(1)`
next to the readable message) rather than only the container's exit status.

Config-value validation rows (illegal enum value, unreachable endpoint) run on
the SAME one-shot pattern with a host-side temp copy of the config —
`cp <cfg> /tmp/<case>.properties; sed -i 's/^<Key>=.*/<Key>=<illegal>/'`, mount
the temp file into the container, and read the exception line. Caveats:

- Re-derive the temp copy from the pristine config for EVERY row — sedding a
temporarily mutated copy for the second row stacks edits (row 2 fires row 1's
validation instead of its own). Recognize the tell: the stack trace points at
the OTHER row's line number.
- The container user cannot read a root-owned 0600 temp copy of the config:
`chmod 644` the temp file, or the run dies with a FileInputStream error before
any validation and looks like an unhandled crash.
- An unreachable-endpoint row must wrap the run in `timeout` (the gRPC producer
start can hang for its full request budget): `timeout 90 docker run --rm …`,
and the fail-fast evidence is the IllegalStateException about the failed
service (`Expected the service ProducerImpl-0 [FAILED] to be RUNNING …`), not
just a silent timeout.
- The temp config is a credential-bearing copy of the production file — delete
it on the host when the rows are done; leaving it widens the secrets surface
beyond the original file's permissions.

## Verifying an outage window lost nothing and duplicated nothing

A stop/restart scenario (gateway half stopped, broker cut, network blocked)
ends with two data-level assertions that log lines cannot prove:

- No LOSS: bucket the downstream rows across the outage window —
  `date_trunc('minute', ts) + interval '30 sec' * floor(extract(second from
  ts)/30)` with count + min + max per bucket. Every bucket populated with
  millisecond-continuous min/max bounds = no gap; an empty bucket inside the
  window is the loss. Compare the newest bound against `date -u` — a boundary
  at "now" mid-write is normal.
- No DUPLICATION: dedup on the table's REAL unique key — read the primary key /
  `pg_indexes` first, then assert `count(*) = count(distinct id) =
  count(distinct <full-key>)` all equal (a re-delivered message was absorbed by
  the deterministic identity). Case prose may name a weaker key (pid +
  sequence); the table's unique constraint is the stricter, correct check —
  note the deviation in the case 备注.
- Persisted-time columns on writer-upserted tables may repeat across rows for
  non-identity reasons (one message fans out to multiple payload rows sharing
  a composite of source fields) — when a naive GROUP BY shows "duplicates",
  check whether the columns you grouped on are actually the identity. A
  false-duplicate panic on the wrong key is resolved by reading the schema,
  not by re-running the count.

## Injecting constructed messages at the ingress TCP port

When a case needs a malformed payload to reach a downstream consumer (poison
message, missing identifier), inject at the collection ingress and let the real
pipeline wrap it — but note the boundary: the ingress stamps CURRENT-generation
headers onto everything it forwards, so an ingress injection can never produce
an OLD-format (header-less) message; that class of case needs the consumer's
internal wire format (next section).

- Find the ingress listen port from the deployed config (`eDCATCPPort`, e.g.
  9006) and the payload schema in the repo (`models/DwMessage.java`): Gson
  parsing is loose, so a field set to an EMPTY STRING parses fine where a
  missing field deserializes to null and dies earlier. Send one JSON object per
  connection: `printf '{...}' | timeout 5 bash -c 'cat > /dev/tcp/<host>/<port>'`.
- Filter through the field-level guards in code before choosing injected
  values: an absent `pid` NPEs at first use (`ipSource.indexOf`); an
  empty-string pid on an ERROR-typed `mt` is rejected by the error handler's
  constructor; the combination that reaches the publisher's poison branch is
  empty-string pid + a normal data `mt`. Read the message-type constants first
  — a numeric `mt` may mean ERROR/PULSE and route the message elsewhere.
- Observe three points: the consumer app log for the poison branch line, the
  buffer queue depth (must NOT grow — the message is ACKed, not requeued), and
  the dedicated backup file (next section). Send one valid message in the same
  window to prove flow continues; the failure-line count must not climb.

## Injecting into a consumer's internal buffer queue (Java-serialized wire format)

When the assertion targets a message the pipeline itself can no longer produce
— an UPGRADE-state row (a pre-upgrade buffered message lacking the
generation/epoch header) — the injection must go directly into the internal
buffer queue the consumer drains, in THAT queue's wire format. Verify the format
from the consumer code first (`SerializationUtils.deserialize(body)` → the queue
carries Java-serialized domain objects, with the header map INSIDE the object,
not in AMQP headers) before choosing a tool: a generic packet-factory (JSON +
AMQP headers) writes the upstream queue's format and is silently wrong for this
queue — the consumer's deserializer rejects it before the assertion branch is
reached.

- Minimal injector: a ~50-line Java class in the scratch dir constructing the
domain object (message string + attributes map with the LEGAL header keys from
the repo's HeaderUtils constants — key names are terse, e.g. `dtms` not `ts`;
a wrong key fails the consumer's header whitelist and the message is silently
dropped, which looks like injection failure, not header rejection). Compile
with `javac --release 11` against the repo's compiled classes plus the AMQP
client jar; run ON the target host with the jars copied out of the consumer
container's lib dir (`docker cp`), plus the slf4j-api jar the AMQP client needs.
- Broker credentials for the local buffer queue come from the broker container's
env (`docker inspect <broker> --format '{{range .Config.Env}}{{println .}}{{end}}'`),
NOT from the gateway's LocalAmqp* config keys — those may reference a different
user. Read them into a shell var on the host; never echo or record the value.
- File transfer to the host: `scp -O -o PubkeyAuthentication=no -o
PreferredAuthentications=password` with the sshpass password — plain `scp`
intermittently falls back to publickey and fails auth.
- Observe the fail-closed branch: the consumer log repeats a retain/refuse WARN
on its retry cadence (~10s), the queue depth holds at the injected count
(requeue, not drop), and — critical for shared deployments — NORMAL traffic
flows THROUGH the same window (queue depth does not grow, downstream writes
continue): a requeued poison message with multiple parallel consumers is not a
head-of-queue block, and proving that live is part of the assertion.
- Recovery row (supply the missing identity): append the missing field to the
state file on the host (backup first). A consumer that re-reads state per retry
needs NO restart — the retain WARN stops and the queue drains within ~30s;
requiring a restart is a wrong assumption, check the read site in code. Then
RESTORE the state file from backup and clean up the injector directory: a
hand-appended state field is test scaffolding, and leaving it would silently
change upgrade semantics for the real deployment.
- Distinguish what the gateway proves from what the downstream consumer does:
the injector case proves the REFUSAL and the FORWARDING (queue drained, no send
failures, no collision errors); whether the downstream database actually
persists the row is the next consumer's case — record the split verdict
explicitly instead of claiming end-to-end.

## Verifying a promised log-backup channel actually writes

A code comment promising "backed up to datalogger, recoverable from disk" is a
claim about a logback logger, and loggers are gated by level variables. When a
dedicated backup file stays 0 bytes after the event that should have written
it, resolve the binding before doubting the code: extract `logback.xml` from
the deployed jar (`docker exec <c> sh -c 'cd /tmp && jar xf <lib>/<app>.jar'`
— `unzip` is usually absent from JDK images) and read which appender and level
variable the logger name binds to; a level fed from an external
`logbackSettings.properties` (e.g. `pubsub_level=OFF`) silently disables the
whole channel. Distinguish the two appender paths: the ERROR-level line goes
to the ROOT rolling log (often carrying the full payload, which partially
rescues the assertion) while the logger.info data dump goes to the disabled
dedicated file. A config level that disables a code-promised recovery channel
is a config-vs-design finding — report the exact logger, variable, and file;
not a product bug and not noise.

## Security findings during probing

Credentials printed in plaintext in container config or startup logs (INFO-level
property dumps) are a reportable finding: note the affected file/log and field
pattern, recommend rotation plus log redaction, and never reproduce the value
in any artifact, note, or reply. A case asserting the opposite ("logs must not
contain plaintext keys") can often be judged directly from evidence already
captured during earlier probing — grep the existing host-side app log for the
key pattern and record the verdict instead of re-running a startup.

## Fault injection when the local broker itself is the case

A case asserting producer-side blocking behavior against the LOCAL buffer
broker (RabbitMQ stop) is the same staged pattern with a bigger blast radius:
stopping the broker cuts BOTH the writer (collection side) and the reader
(publishing side) of the local queue at once, and both must reconnect on
recovery. Capture before stopping: downstream data max-timestamp, log line
counts, queue depth, container uptime. During the window expect the blocking
semantics pair on the collection role — a bounded attempts WARN (`persist
attempt N/N returned false`) followed by a holding ERROR (`unavailable;
holding record and retrying`) repeating on an exponential backoff, plus the
listening port held open and inbound collection connections accumulating in
CLOSE-WAIT (backpressure without ACK — data held in memory, not dropped).
Count the "accept loss"-style give-up lines: they must stay 0. On recovery,
the holding lines stop within ~10s, the queue first spikes (held records
flush in) then drains, and the outage-window bucket + unique-key checks (next
section) prove no loss and no duplication.

A combination row (stop broker AND restart the collection process) that was
not live-run gets a split verdict: live evidence for the reachable branch,
and the interrupt-exit semantics from code (the persistence loop's
interrupted branch: explicit `manual recovery may be needed` log + return,
never a silent swallow) — grep the running log for the exact message to check
whether an organic occurrence already exists before claiming it is untested.

## Fault injection when the broker cannot be stopped

Cloud-managed brokers (aliyun/acs instances) offer no "stop broker" control.
Inject the equivalent failure at the network layer on the gateway host:

1. Resolve the endpoint's real IPs first (`getent hosts <endpoint-domain>`) —
   NLB-style front-ends resolve to MULTIPLE IPs; block every one of them or the
   long-lived connection on the unblocked address keeps the pipeline alive.
2. Derive the ACTUAL established port from connections, not from config:
   `ss -tnp state established '( dport = :8080 or dport = :8081 )'` filtered to
   the service's pid. A gRPC client may honor a config endpoint port for
   address resolution but build its channel on a different port of the same
   NLB — blocking the config port silently does nothing (a first observation
   of continued downstream writes is the tell, not a success). Treat
   config-port vs actual-port divergence as a finding in its own right.
3. Inject: `sudo -n iptables -I OUTPUT -p tcp -d <ip> --dport <port> -j DROP`
   (both IPs). Note that iptables DROP affects NEW connections; an already
   established channel dies too once its keepalive/heartbeat can no longer be
   answered — observe the effect, do not assume it.
4. Observe the negative window (~60–90s): producer retry/failure WARN lines in
   the host-side app log (`grep -cE '<send failed>'` climbing), and the local
   buffer queue depth growing (`rabbitmqctl list_queues` — messages climbing
   from 0 into the thousands is the direct "unacked messages are requeued, not
   lost" evidence).
5. Remove every rule (`iptables -D OUTPUT …` for each; verify `iptables -L
   OUTPUT -n | grep -c DROP` → 0), then observe recovery: queue depth drains to
   0 within ~60s, failure lines stop, and downstream (database partition
   `max(timestamp)` / row counts) keeps advancing. Iptables rules are the one
   injection artifact that must be provably cleaned up.

## Skipping specific steps on user direction

The user may direct case-by-case execution with SPECIFIC steps skipped (e.g.
  every step touching one local dependency such as the local message broker):
execute the remaining steps normally, record the skipped steps with their
reason in the same verdict row — the case is partial / verified-with-gap, not
blocked — and keep the skipped step queued for when its dependency becomes
available (a dual environment's switch may make it executable later).
