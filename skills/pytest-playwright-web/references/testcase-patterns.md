# Playwright testcase patterns

## Ordinary testcase

Use the runtime-managed page so failures retain evidence:

```python
import pytest
from playwright.sync_api import expect


@pytest.mark.rigor_source(
    automation_id="AUTO-014",
    requirements=["REQ-008"],
    test_points=["TP-006"],
    test_cases=["TC-014"],
)
def test_checkout_summary_matches_cart(web_page, webtest_config):
    """TC-014 / TP-006 / REQ-008: checkout displays the selected cart total."""
    web_page.goto(f"{webtest_config.base_url}checkout")
    expect(web_page.get_by_test_id("order-total")).to_have_text("$42.00")
```

Prefer role, label, placeholder, text, or test-id locators. Put selectors and
interactions in a project Page/Component Object when they are reused. Use CSS or
XPath only when the product exposes no stable semantic locator.

Keep the automation/provenance id in the marker (or a docstring), never only in
the test node name: pytest plugins decorate node ids (pytest-playwright appends
`[<browser>-<id>]`), so a downstream tool matching a clean `AUTO-###` token won't
find it. Rewriting the parametrize id to satisfy such a tool is the wrong fix.

## Project authentication fixture

Authentication remains project-owned. Observe a manually created page before an
operation that can fail:

```python
import os
import pytest


@pytest.fixture
def authenticated_page(webtest_config, web_observer, browser):
    context = browser.new_context()
    page = web_observer.observe(context.new_page())
    page.goto(f"{webtest_config.base_url}login")
    page.get_by_label("Email").fill(os.environ["WEBTEST_USERNAME"])
    page.get_by_label("Password").fill(os.environ["WEBTEST_PASSWORD"])
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(f"{webtest_config.base_url}home")
    yield page
    context.close()
```

For reusable `storage_state`, create it in a session fixture and create a fresh
browser context per testcase. Never persist authenticated state in source control.

## Synchronization and assertions

- Wait for the DOM, URL, response, download, or application state that proves the
  action completed. Do not use a fixed timeout as a substitute.
- Assert the user-visible or contract-visible result. Element existence is
  insufficient when the requirement concerns value, state, navigation,
  persistence, or a side effect.
- For a relevant network contract, combine the action with `expect_response` and
  assert both the response and resulting UI state.
- Negative tests must fail when the rejected action unexpectedly succeeds.

Use `pytest.skip` only for an explicitly declared, independently verified
environmental precondition. Never catch broad exceptions to accept a weaker
fallback state.

## Proving an absence before skipping

A `pytest.skip` message like "no row of this kind under the current filter" is a
claim about the PRODUCT, so it needs product-level evidence, not a reading of the
view. Before writing it:

1. Replay the endpoint the page itself calls, for EVERY page, with the page's own
   query and body, and count the rows the case needs (the negatives, the improving
   actions, the zero-sample rows).
2. Put that count in the skip message, e.g. "…: 全量 10584 行中 trend<0 有 5475 行" —
   a skip that names the measured population is reviewable; "no data" is not.
3. If the count proves the rows exist, the case is not skippable: either the view
   hides them (report a defect, keep the strict assertion) or the case is querying
   the wrong slice (fix the parameter, not the expectation).

A filtered, sorted or paginated view can hide an entire category behind a default
filter, a status mapping, or a capped load, so it never proves absence — and
hardening the case around that view turns a real gap into a permanent green.

## Covering an edge state the data never produces

A requirement that names a fallback ("when the code is unmatched show the code
only", "when the name is missing …") describes a state the environment may never
reach: real feeds usually keep the two fields bound together, so the
missing/unmatched combination has zero natural rows. Do not drop the case and do
not soften the assertion — establish the fact, then exercise the render directly.

1. Prove the absence against the source of truth over ALL time, not the default
   window: count the target combination itself (name empty or a placeholder AND
   the code column non-empty; id zero AND code present; …). A named population in
   the report ("12.6 亿行中 0 条") is reviewable; "no sample" is not.
2. Verify the RENDER by intercepting the response the view requests and blanking
   one row — no data mutation, no shared-environment write:

   ```python
   API = "**/services/<svc>/api/v1/<resource>/**"

   def handler(route):
       resp = route.fetch()
       body = resp.json()
       rows = body if isinstance(body, list) else body.get("data", [])
       if rows and isinstance(rows[0], dict):
           for key in list(rows[0]):
               if key.lower() == "modelname":   # compare case-insensitively
                   rows[0][key] = None          # simulate the missing state
       route.fulfill(response=resp, body=json.dumps(body))

   page.route(API, handler)   # register BEFORE the navigation that loads the view
   ```

   Keep the untouched rows in the SAME load as the control group: the injected
   row proves the fallback, its neighbours prove nothing else regressed. Log the
   original value, the injected value and the keys the response actually used —
   the JSON key may differ from the requirement wording, and a silent no-op
   injection reads as "the fallback works" when nothing was changed.
3. Record what the fallback IS, per product line. Two lines can implement the
   same field differently — a bare interpolation (`{{row.modelName}}`) renders an
   EMPTY string where `row.modelName || '-'` renders a dash — so a result from one
   line does not transfer to the other, and "shows a placeholder" is not the pass
   condition unless the requirement says so. The usual intent is that the
   REMAINING field still identifies the entity.
4. State the evidence boundary: this is a render-layer proof, and the data-layer
   fact stays "no natural sample, counted at N rows". Never present an injected
   response as evidence that the product handles real data, and never let it
   substitute for a case the data could support.

## Reading the deployed frontend bundle

When a snapshot of the view raises a question the DOM cannot answer (which
filter dropped these rows, what mapping turned this status into that label, is
this control a hard cut or a display toggle), read the bundle that is actually
deployed instead of probing the UI again:

```bash
curl -s http://<host>/<app>/ | grep -o 'assets/index-[A-Za-z0-9_-]*\.js'   # entry bundle
curl -s -o /tmp/app.js http://<host>/<app>/assets/index-<hash>.js
grep -c 'someStateKey' /tmp/app.js                                        # minified, strings survive
```

Then print a ±300-character window around each hit (`re.finditer` over the file)
to read the surrounding chain: the state defaults, the `useMemo` that derives the
rows, the label map. This answers "why 2858 rows" in one pass — e.g.
`[...Kt].sort((a,b) => metric(b) - metric(a)).slice(0, Math.ceil(Kt.length * C / 100))`
with `C = 30` is a truncating filter, not a rendering bug. Check the arithmetic
against the observed row count (`10584 - ceil(10584*0.1) = 9525`, `ceil(9525*0.3) = 2858`)
before writing any defect. Keep the downloaded bundle out of the repository.

Reading the bundle also settles which labels and enum values the front end can
emit — the authority for the rule tables below.

## Component-library controls

Portal-rendered controls (Ant Design `Select`, `Popover`, `Slider`, `Segmented`)
mount outside the toolbar, so a click on the trigger then a DOM lookup scoped to
the toolbar finds nothing. Drive them by the trigger's `aria-label` (app-provided
and stable across builds) and then address the option by its visible text in the
portal:

- Select: click trigger, `wait_for` the `.ant-select-item-option` with the target
  text, click it, `Escape`.
- Slider (0–100, step 10): click the handle, then keyboard — `Home` for the
  minimum, `ArrowRight` once per step. Clicking the track by coordinate is
  unreliable in headless.
- A multi-select renders EVERY candidate as `.ant-select-selection-item`, so its
  tag list cannot tell you what is selected; assert the multi-select's effect on
the dataset (a count in the toolbar, a row count) instead of its tags.

## Test-side rule tables

A rule table inside the test (`{"<label>": (ratio_gt_1, trend_gt_0), ...}`) is
code, and it drifts from the implementation exactly like a selector does. Derive
every entry from the product's own mapping (the bundle's label map plus the
condition function beside it) and enumerate ALL labels the product can emit —
an invented entry is worse than a missing one: it looks checked-in and correct,
and the wrong tuples only surface the day a case finally reaches that branch.
When a case is widened to cover previously unreachable categories, re-derive the
table first; a passing suite that never entered those branches proves nothing.

## Defect-regression cases

When a case exists to lock in a fix, write the assertion for the POST-FIX
behaviour and let it fail until the fix ships: keep the observed value and the
expected value in the same failure message, note the tracker id in 备注, and never
relax the expectation to today's implementation to get a green run. A regression
case that passes against the buggy build is worse than no case.

## Test data generated per case

Input files belong to the case, not to the repository: build them with the
`tmp_path` fixture at the step that uploads them, through two tiny helpers.

```python
def _csv(path, rows, header="Model起始,Model结束,Model别名"):
    path.write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return str(path)


def _blocks(start, count, span=1):
    """count non-overlapping intervals, `span` numbers each."""
    rows, cursor = [], start
    for i in range(count):
        rows.append(f"{cursor},{cursor + span - 1},A{i + 1}")
        cursor += span
    return rows
```

- Give every case its own value range (800000…, 900000…, 910000…, one block per
  case). A flow that imports into PAGE MEMORY and deliberately never saves still
  ACCUMULATES rows, so two cases sharing a range leave the second one tripping the
  cross-row interval validator the first one created — a self-inflicted red that
  reads like a product defect and sends you to the product source for nothing.
- Generate the illegal inputs too: a fake binary (write `b"PK\x03\x04…"` to an
  `.xlsx` name) and a valid file renamed to `.txt` prove the format gate without
  any real fixture on disk.
- Files land under `pytest-<n>/test_<case>_0/` (`_current` symlinks the newest),
  re-created on every run, so the suite is self-contained on any host: the only
  external prerequisites stay the credentials and the base/plant selection in
  `.env`. Say so when the user asks whether the CSVs were prepared beforehand —
  quote the generated bytes and the run timestamp rather than just answering yes.
