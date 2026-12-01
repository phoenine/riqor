# DevExtreme widgets in Playwright tests

DevExpress DevExtreme (`dx-data-grid`, `dx-dialog`, `.dx-toast`, popups) renders a lot of
chrome and virtualises rows. Playwright assertions written against "just query the DOM" break
in ways that look like product bugs but widget behaviour. Each rule below was verified on a
live grid; re-check the selector before trusting it, DevExtreme changes class names across majors.

Scope: WIDGET behaviour only (selectors, virtual scroll, timing, validation signals). The
surrounding execution recipe for an Angular + DevExtreme admin page — reusing the project's own
framework, per-tenant prerequisite switches, data seeding/restore, probe credential paths — is
`test-execution` → `references/angular-devextreme-admin-ui-automation.md`. Extend one of these
two files; a third copy of the same rules drifts within a month.

## Rows: DOM count is not the row count

The grid only keeps the visible window (~40 rows here) in the DOM, so
`locator('.dx-data-row').count()` returns 40 whether the data has 40, 100 or 2000 rows.

- Total rows: read `aria-rowcount` off the **inner** `.dx-datagrid` element, not the host tag.

  ```js
  (sel) => {
    const host = document.querySelector(sel);          // e.g. 'dx-data-grid.my-grid'
    const inner = host && host.querySelector('.dx-datagrid');
    return inner ? inner.getAttribute('aria-rowcount') : null;
  }
  ```

  Measured: 100 rows → `"100"`, empty grid → `"0"`. Fall back to `max(row-number column)` only
  as a last resort — that equals the rendered window size while scrolled to the top, not the total.
- Row number column is a real absolute index (`td[aria-colindex="2"]` here), so it is fine for
  asserting "line numbers renumber after delete", just not for counting.
- To act on the *last* row: set `scrollTop = scrollHeight` on `.dx-scrollable-container`, wait
  ~1s, re-query `.dx-data-row`, and assert its row number equals the total — `.last` before
  scrolling is the end of the rendered window, which is a different row.

## Selection and bulk actions

- Row selection checkbox is `.dx-select-checkbox` with `aria-checked="true|false"`; the header
  select-all lives inside `.dx-header-row`.
- **Header select-all is a toggle**: clicking it when rows are partially selected clears
  everything (measured: 3 rows, click twice → selected goes 3 → 0). Never click it twice.
- For a cleanup that must delete EVERYTHING, use the header select-all ONCE and verify it by the
  action's own count (button label `批量删除 (N)` / the confirm dialog's `删除选中的 N 条`), then
  re-read the total after the action and assert it is 0. Iterating rows and clicking each
  `aria-checked="false"` one only reaches the rendered window, so "clear the table" leaves the
  un-rendered remainder behind (measured: a 100-row cleanup removed 40 and silently left 60).
  Per-row iteration is correct only when the total fits one window.
- Never trust checkbox state as evidence of selection; read the count off the action that consumes
  it. A seed/cleanup helper built on DOM row iteration is the same bug one level up: verify the
  result with `aria-rowcount`, not with `.dx-data-row` count.
- A bulk-action button usually renders its count in the label (`批量删除 (2000)`) and is
  `disabled` when nothing is selected. Assert the label, not the DOM selected-row count — the
  count comes from the widget's full key list, so it is correct while the DOM only holds 40 rows.
- Widgets inject hidden `<input>`s into cells and rows. Counting `input` globally gives 4 per row
  where there are 3 editors; scope to the editor class (`input.<your-input-class>`) or
  `input:not([type=hidden])`.

## Dialogs

DevExtreme confirm dialogs are plain DOM, not native `confirm()`:

```
.dx-dialog .dx-toolbar-label       -> title
.dx-dialog .dx-dialog-message      -> body text
.dx-dialog .dx-dialog-button .dx-button-text -> ["是", "否"]  (localised, NOT 确定/取消)
```

Write the expected button labels from the live page, not from intuition — this default pair trips
over "click 确定" style assertions.

## Popups are two elements

`dx-popup` host elements stay in the DOM as empty shells, so `locator('.my-popup').count()` can be
`2` while only one dialog is open and the content is elsewhere. Look inside `.dx-overlay-wrapper`
for the visible instance, or match on the inner content class
(`.my-popup-dialog`) rather than the popup tag.

## Toasts expire faster than your assertion

`.dx-toast-message` lives 2–3 s. `click save → wait_for_timeout(2000) → read toasts` regularly
reads an empty list, which turns a real "validation blocked the save" assertion into a mystery
failure while the same assertion passes in a neighbouring test by luck.

```python
def watch_toasts(page):
    page.evaluate("""() => {
        window.__toastLog = [];
        if (window.__toastObserver) window.__toastObserver.disconnect();
        const push = () => document.querySelectorAll('.dx-toast-message').forEach(e => {
            const t = (e.innerText || '').trim();
            if (t && !window.__toastLog.includes(t)) window.__toastLog.push(t);
        });
        push();
        window.__toastObserver = new MutationObserver(push);
        window.__toastObserver.observe(document.body, {childList: true, subtree: true, characterData: true});
    }""")

def watched_toasts(page):
    return page.evaluate("() => window.__toastLog || []")
```

Call `watch_toasts` before the action, then assert over the accumulated list. Keep `wait_toast`
polling for the synchronous happy path; use the observer whenever the assertion is about a message
that may already be gone.

## Empty state and validation signals

- Empty grid text lives in `.dx-datagrid-nodata` (localised), not in the page's own empty class.
- Cell-level validation may have **no text node at all**: the pattern is an invalid class on the
  editor (`input.my-input--invalid`) plus a `mat-icon` marker, with the message only in a tooltip.
  Asserting "there is no error `<small>`" then passes vacuously. Count invalid editors
  (`input.my-input--invalid`) or error markers instead, and if the message text matters, collect
  tooltip content by text ("contains <keyword>") — tooltips are usually pre-rendered in the DOM.
