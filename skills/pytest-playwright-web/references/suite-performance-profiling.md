# Profiling and cutting a slow Playwright pytest suite

Use when the suite is "green but slow" and the user asks why it takes so long. Work
from measurements, never from guesses, and end with a before/after delta on the same
worktree (the same HEAD + the same uncommitted WIP).

## 1. Baseline with per-test durations

```bash
env -u PYTHONPATH .venv/bin/python -m pytest -q --durations=0 --durations-min=0.01 -rf
```

Parse the `slowest durations` section into `(node, phase, seconds)`; aggregate per
module and per node to find the movers. Tee the run to a file so you can diff it later.

## 2. Split the buckets before touching code

Expect the time to land in four places, and size each before fixing:

- **Fixture SETUP** — every function-scoped entry fixture re-navigates from scratch
  (new context + goto + settle) and per-story fixtures repeat the whole nav path.
- **Test BODY (`call`)** — multi-step navigation and view-render waits.
- **Hardcoded `wait_for_timeout`** — grep the literal values and sum them; that total
  is a FLOOR, because a sleep inside a retry loop runs once per iteration.
- **Dead readiness waits** — see 3; usually the single biggest win.

## 3. Find dead readiness waits

A `wait_for(state="visible")` on an element that is present in the DOM but permanently
"invisible" to Playwright (mid-animation card, overlay, zero-size container) burns the
ENTIRE timeout and then proceeds — and a `try/except` fallback chain multiplies it. A
pytest plugin that wraps every view's `wait_ready` and APPENDS
`label<TAB>elapsed<TAB>nodeid` to a FILE is the way to find them (a `print` is captured
and discarded on pass, so stdout shows nothing): a value pinned exactly at the timeout
is the signature. Fix by polling a signal that really becomes true (`count() > 0`,
`state="attached"`, non-empty `all_inner_texts()`) under ONE deadline, not a chain of
fixed timeouts — and prefer the anchor the view's own helpers already click on.

## 4. Read one slow test's real internal timeline

`pytest <file>::<test> -s -q` — with `-s` the framework's own stderr log (loguru and
friends) is not captured and prints the step-by-step timeline with timestamps. A plain
`-q` batch hides it on pass; that is why the batch log looks empty.

## 5. Fix, then prove the delta

Re-run the full suite with `--durations=0` into a NEW file (never overwrite the
baseline) and compare per node before→after. Two traps:

- A "regression" that is only accounting: moving a wait out of the test body into a
  fixture RAISES `setup` and LOWERS `call` with the same total. Compare TOTALS, not one
  phase, and check no node is genuinely slower.
- Do not chase the `setup` number alone: the entry fixture's blind settle may simply
  have moved the same wait the test used to do in its body.

Also reduce the fragile primitives while you are in there — `wait_until="networkidle"`
on a polling SPA times out at 30s and flakes, and blind post-navigation `wait_for_timeout`
should become an explicit wait on the next element the flow needs.
