# Verifying an implementation-level assertion from the repo

Use when a case's assertions are CONTRACT-level rather than deployment-level —
deterministic identity/ID encoding, protocol constants, fixed partition routing,
cross-service wire compatibility. The evidence is code-vs-code, not live traffic;
run it against the ACCEPTANCE REVISION, not whatever the working tree happens
to have checked out.

Two shapes, often combined in one case: a single side's own unit tests at the
acceptance revision, and CROSS-LANGUAGE equivalence against a shared vector file
that both sides must satisfy.

## Read branch content without switching the user's working tree

Working trees usually sit on `master`/`develop` while the acceptance revision is
a feature branch, and a checkout in a Profile repository is a
confirmation-gated mutation. Export instead:

```bash
# whole subtree(s) → scratch, runnable
mkdir -p $SC && git -C <repo> archive <ref> <pkg-dir> <tests-dir> | tar -x -C $SC
# one file
mkdir -p $SC/<pkgpath> && git -C <repo> show <ref>:<path> > $SC/<pkgpath>/<file>
# inspect only (no export)
git -C <repo> ls-tree -r --name-only <ref>
git -C <repo> grep -n '<pat>' <ref> -- <path>
```

`<ref>` may be a remote-tracking ref (`origin/<branch>`); those are normally
already fetched.

## Run the smallest pure unit, not the project build

An identity/encoding function is usually dependency-free. Compile or import just
that unit plus a small generated driver instead of invoking the project's
build (gradle/maven pulls a distribution and the full dependency set for one
pure function):

- Python: `sys.path.insert(0, <exported tree>)` then import the module — stdlib
  only for hashing/UUID/JSON encoders.
- Java: `javac --release <major> -d <out> <Class>.java <Driver>.java`, then
  `java -cp <out> <Driver>`. Match `--release` to the TARGET runtime's major
  version — a class compiled by a newer local JDK dies on an older target JVM
  with `UnsupportedClassVersionError`.
- When the repo's own test RUNNER cannot be installed (offline host, no pytest /
  project deps available), the case is still executable: port the repo's test
  into a standalone driver that imports the REAL production objects and asserts
  the same conditions. The repo's test file stays the source of truth — copy its
  fixture VERBATIM (domain constructors take many positional args; a hand-rolled
  object diverges silently and the resulting failure reads as a product defect)
  and cite the original test function names in the verdict so a reader can map
  each assertion back. Driving BOTH implementations of one interface (a durable
  /SQLite spool vs an in-memory one) reproduces the repo's parametrized parity
  assertion in the same run. A row of that test which needs a live database
  stays a recorded coverage boundary, not a blocker.

## Running the repo's own test classes when the build tool is absent

The port-a-driver fallback above is for a single pure unit. When the case's
evidence should be the repo's ACTUAL test suite — isolation boundaries, batch
ordering, retry/offset semantics a hand-written driver would only re-implement
— and the project's build tool is missing while its dependency MIRROR is
reachable, compile and run the UNMODIFIED test classes instead. No porting, so
every assertion keeps the authors' own fixture, and the verdict can cite their
test method names.

1. Export source at the acceptance revision (previous section) — the main tree
   AND the test tree, into one scratch dir.
2. Read the dependency versions and the mirror from the project descriptor
   (`pom.xml` `<dependencies>` + `<repositories>`), then `curl` each jar from
   that mirror — use the project's own mirror, not the public default; the one
   it was built against is the one reachable from that network. Do not try to
   enumerate the whole set up front: services pull client SDKs for several
   message protocols, metrics, pools, and drivers. Let `javac` report what is
   missing and fetch the next jar.
3. `javac` the whole main tree first, THEN the test classes plus their fixture
   helper class (the target test usually cannot compile without it). Match the
   source level to the code: a modern service uses switch expressions, records,
   and pattern matching, so an older `--release` fails outright — use the major
   the project targets.
4. Run the classes with `org.junit.runner.JUnitCore <Class> ...`, or a ~15-line
   driver that prints `run=`/`fail=` per class plus each failure's first line.
   The default runner output buries per-class counts, which is exactly what the
   execution record needs.
5. Map each assertion to the test METHOD that covers it and cite those names in
   the verdict — a case with three assertions needs three named tests, not one
   green class.
6. Build the offline compile/run environment ONCE per repo and REUSE it for
   every later case in the session: keep the downloaded `jars/`, the compiled
   main tree, and the compiled test tree in the scratch dir. A later case that
   needs one more test class only re-`javac`s that class into the SAME
   test-output dir and re-runs the driver — re-hunting the dependency set per
   case is the expensive part, and the project's mirror list does not change
   between cases.
   When compiling into an EXISTING test-output dir, put the jars AND the
   main-output dir AND the test-output dir all on `javac`'s classpath
   (`-cp "<jars>:<main-out>:<test-out>"`): the repo's own test classes share a
   fixture-helper class that lives only in the test tree, so omitting that dir
   fails with `cannot find symbol` on the helper — a message that reads like a
   missing dependency and sends you hunting for one more jar that does not
   exist.

Pitfalls that read as a product defect but are harness config:

- A MISSING SLF4J BINDING silently no-ops logging, so a test that attaches a
  log appender and asserts on captured lines FAILS while the same suite is
  green everywhere else. Add the binding matching the project's logging stack
  (e.g. `slf4j-reload4j` + `reload4j`) and re-run before recording anything.
- When the test classes were compiled against one logging artifact and you add
  a second implementation of the same packages (`log4j-1.2.17` vs `reload4j`,
  both `org.apache.log4j`), keep only ONE on the RUNTIME classpath — duplicated
  classes make the appender the test attaches and the logger the service writes
to different objects, so the log assertion fails for a reason unrelated to the
  code.
- A run where ONLY the log-assertion test(s) fail and every behavioral test
  passes is the signature of the two bullets above. Fix the classpath and
  re-run; record the environment fix in the case 备注 so the next executor does
  not re-derive it, and do not write it up as a regression.

## Running the repo's PG integration suite on a self-provisioned ephemeral DB

When the case's evidence should be the repo's own DATABASE integration tests
(concurrency claim, transaction rollback, completion-cursor prefix — semantics a
hand-written driver would only re-implement), provision a throwaway environment
rather than touching a shared database:

1. Create a scratch virtualenv and install the runner plus the suite's declared
   deps: `uv venv --python <major> <dir>/.venv`, then
   `uv pip install --python <dir>/.venv/bin/python pytest==<pinned> <driver> …`.
   Read the pins from the suite's `requirements.txt`; skip protocols the case
   does not exercise (a message-queue client SDK is not needed to run the DB
   cases).
2. Such suites usually boot their OWN database from local binaries
   (`initdb`/`pg_ctl`) into a temp dir on an ephemeral loopback port, and SKIP
   when the binaries are missing. Provide them (e.g. `brew install
   postgresql@17`, keg-only, no service) and point the suite at them with its own
   env var (`PIPELINE_V2_TEST_PG_BIN`). Skip-not-fail also means an unconfigured
   host reports green-by-omission — read the collected/skipped counts, not just
   the exit code.
3. Export EVERY path the suite reads. Integration suites commonly load schema DDL
   by RELATIVE path from the repo root (`SQL/<pkg>/001_*.sql`), so exporting only
   the package + test trees dies with `FileNotFoundError` on the DDL — put each
   referenced dir in the `git archive` invocation.
4. Run the whole file, then re-run with `-k` the handful of NAMED tests that map
   to the case's assertions, so the record can cite method names (same rule as
   the Java suite above).
5. The venv and the DB binaries are set up once per host and REUSED for every
   later DB case in the session.

A hand-assembled schema fixture is NOT the production schema. Before judging a
dedup/coverage assertion on it, diff the fixture against the repo's real
migration file (the fixture's own header usually names it, e.g. a comment saying
it is the "component-level schema fixture" folded into one consolidated
migration): a differing PRIMARY KEY or set of partial indexes changes what "one
row per key" even means, and the ephemeral run papers over that while staying
green.

## A contract case whose transport the deployment does not run

A case can assert a TRANSPORT-level contract (commit only the contiguous
completed prefix, never the poll tail; a released partition's previous owner
must not commit or ACK again) while the deployment runs a DIFFERENT transport —
an AMQP/remoting consumer that ACKs inline and keeps no committed offsets at
all. The deployment then cannot exercise the contract, and the live path must
not be stretched to fake it.

1. Read the deployed transport/protocol out of the running pod's env
   (`…_TRANSPORT`, `…_PROTOCOL`) BEFORE designing the evidence. When it differs
   from the transport the case asserts, the case is a REVISION-level case.
2. Prefer the repo's OWN transport suite — it commonly drives a REAL client
   library against an IN-PROCESS mock broker, so no external cluster is needed.
   Check the fixture before concluding a cluster is required: it may resolve the
   client's bundled shared library by an OS-specific path and self-`pytest.skip`
   elsewhere, so a run on another host reports green-by-omission (read collected
   and skipped counts, not just the exit code). Pin the client to the version in
   the project's `requirements.txt` — a newer local wheel can change the mock
   broker's behavior. `Connect … failed` lines emitted after the mock cluster is
   destroyed are teardown noise, not failures.
3. Drive the pure contract object directly as well (the assignment/offset
   tracker class), printing each step's raw observation: deliver out of order →
   what is committable after each completion; revoke + re-assign → what the old
   holder's token can still do. The record then carries the SEQUENCE, not just
   "the repo test passed".
4. Label the tier and register the gap the deployment cannot cover: the
   transport-specific operational part (multi-replica rebalance/rescale
   long-run stability) belongs to its own risk item, and the verdict names both
   the revision the code evidence came from and the deployment-side gap.

## Cross-language oracle: prove ONE oracle before comparing sides

1. Locate each side's copy of the shared vectors file (commonly `docs/` on one
   repo, a test-data path on the other) and `diff` the two copies FIRST.
   Byte-identical means a single oracle, and any agreement between the sides is
   then meaningful. If the copies differ, THAT is the finding — two sides each
   validating their own constants proves nothing, and the cross-language claim
   is unverified regardless of how green each side's tests are.
2. Read the vectors' structure before running it: sections typically cover
   identity vectors, lock/namespace vectors, and partition vectors, each with an
   input, the canonical encoding, and the expected derived value. Cover EVERY
   section — validating only the first one is a coverage hole that reads as a
   pass.
3. Generate the driver FROM the vectors file; never hand-copy expected values
   into a test. Hand-copied expectations merely re-run the repo's own test and
   add no independent evidence. Emit the source programmatically (escape
   properly — a vector whose text field contains quotes breaks a hand-built
   string literal) and diff the runtime output against the oracle.
4. Compare three ways per vector: oracle vs side A vs side B, reporting the
   section each row came from. A three-value match is the assertion; a two-way
   match where both agree with each other but not the oracle is a real defect
   in BOTH sides.

## Judging divergence between two implementations of one contract

The vectors define the CONTRACT; an implementation may legitimately cover more
than the contracted set, or the two sides may disagree outside it.

- Judge PASS on the contracted set and record the divergence as a BOUNDARY item
  tied to the risk-register entry that already tracks it — not as a case
  failure. Never let out-of-contract divergence downgrade the contracted rows.
- Enumerate each side's actual set rather than assuming symmetry: probe the
  lookup with a loop that catches the exception per member
  (`for n in <members>: try <lookup(n)> except → record`). One side may implement
  a superset and the other may throw on the extras; state which is which.
- Flag it as an OPEN QUESTION for the developer, precisely: is the narrower
  side's omission by design (the branch is never reached in that language) or a
  missing implementation that will throw at runtime if that path is ever taken?
  Report the probe output; do not decide it for them.

## Cross-generation non-collision rows

Assert the property directly rather than arguing it: compute the identity for
the SAME secondary key across several generation markers — including the extreme
value of the underlying integer type — and assert the result set's cardinality
equals the number of generations. This is the row that proves "same counter,
different generation, no collision" without needing a live upgrade.

## Recording the verdict

Cite per-side evidence and the layer it came from: the oracle file path,
byte-identity of the two copies, the exact command that produced each side's
output, and the code locations (`<Class>.java` Lxxx) for the divergence probe.
The verdict text should let a reader re-derive every number without re-running
anything. If one side's implementation could not be built (missing runtime) but
its pure unit ran standalone, say so — that is a legitimate coverage note, not a
blocker.

State the TIER in a repo-suite verdict, not just the status: name the environment
the suite ran in (ephemeral DB from local binaries, offline-compiled classes) and
the acceptance revision, and never let it stand in for a deployment verdict. When
the case's acceptance scope is the deployed system, pair the code-tier pass with
the deployment-side checks or record the deployment side as an explicit gap:
actual replica/connection count (`pg_stat_activity` grouped by
`application_name`), real lock usage (`pg_locks` where `locktype='advisory'`),
the de-dup property measured on LIVE rows, and a schema-vs-migration diff.
