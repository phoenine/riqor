# Migration / schema-change case verification

For cases whose subject is a database migration script (partitioning, extension
install, table rebuild, index set change) rather than a running service.

1. **Pin the artifact you ran.** `git -C <repo> show <rev>:<path> > <scratch>/<file>.sql`,
then record sha256 + line count in the case 备注. A migration verdict without the
exact script hash is unreproducible.
2. **Install the REAL dependency at the pinned version.** Build it against the
target server: `make PG_CONFIG=<prefix>/bin/pg_config && make install` — PGXS
lives in the server dev tree, so `PG_CONFIG` is mandatory. Then confirm the
version that will actually be loaded: `grep ^default_version
<sharedir>/extension/<ext>.control`. A shim that mimics only the API the script
touches is acceptable ONLY to capture the registration call — never to support a
version claim.
3. **Run the script unmodified** against a throwaway cluster
(`initdb -A trust --no-locale` + `pg_ctl -o "-p <free-port> -h 127.0.0.1"`),
after creating the pre-existing objects the script assumes (role, schema,
shares, base tables). Never edit the script so it passes.
4. **Assert STRUCTURE, not just `rc=0`:** partition count, count of `DEFAULT`
partitions, distinct partition WIDTHS, primary-key column ORDER (the partition
key must be in it), inherited index count on each child, the extension's config
row (`partition_interval / premake / retention / automatic_maintenance`), and
the scheduler row's name + schedule + command.
5. **Verify every major version the deployment may run.** Install 4.x, run,
record; install 5.x, run, record. Behavior differs between majors (auto-created
`DEFAULT` partition, changed control-file defaults), so a single-major pass is a
PARTIAL, not a pass.
6. **When the real scheduler cannot be installed locally,** capture the
registration with a shim function (idempotent upsert keyed on the job name) and
verify the REAL row on the deployed instance read-only:
`SELECT jobid, jobname, schedule, command FROM cron.job WHERE jobname = ...`.
Compare the deployed command TEXT with what the script emits — a missing
session-timezone prefix on the deployed row is a config-drift finding, because
the maintenance session then follows the database/role default timezone and
retention/premake boundaries only coincidentally line up.
7. **Run the repo's own migration test at the acceptance revision** — `git show
<rev>:<tests path>` into a mirror tree shaped like the repo, then
`python -m unittest discover -s <tests dir>`. It covers what structural queries
cannot: index inheritance onto children, duplicate delivery allowed by a
non-unique child index, delete/rebuild preserving a shared sequence, and the
scheduler being invoked under a non-UTC session.
8. **A re-run of a non-idempotent migration is DESIGNED to fail and roll back.**
Assert `rc != 0`, no duplicate config row, unchanged child count, and
pre-existing data intact. If the case's 预期结果 says "no error", the WORDING is
wrong, not the product — rewrite it to the implemented semantics and cite the
design line.
9. **Check structural reachability before failing a branch.** A step that only
touches a table the same script created moments earlier ("drop an empty DEFAULT
partition") cannot observe a non-empty one; record it as structurally
unreachable with the reason, rather than failing the case. The real rejection
point is usually the un-guarded `CREATE TABLE`.
