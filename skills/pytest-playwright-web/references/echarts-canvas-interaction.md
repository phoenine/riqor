# Deterministic ECharts canvas interaction

How to click a mark inside an ECharts chart (a drill, a tooltip trigger, a
filter) without a screenshot/vision step. Prefer this path: the vision model is
slow (tens of seconds per screenshot) and unreliable on dense charts, while the
instance gives an exact, reproducible point.

## Procedure

1. Locate the chart instance. Prefer the instance that actually HAS data — a
   page keeps duplicate `.echarts-for-react` divs alive and an empty one often
   comes first.
2. Read `getOption()` and classify the series: the click formula depends on the
   chart family, not on its screenshot.
3. Pick a REAL data item (non-null, inside the item's own time/value span) and
   convert it to a pixel inside the chart canvas with `convertToPixel`.
4. Add the canvas rect offset to get PAGE coordinates, then click with a trusted
   input: `page.mouse.click(x, y)`.
5. Verify with a business predicate (the target view/state appeared). Only if the
   deterministic click fails AND no instance was readable, fall back to the vision
   path.

## Getting the instance

```js
const insts = [];
document.querySelectorAll('.echarts-for-react').forEach((dom) => {
  let inst = null;
  try { if (window.echarts) inst = window.echarts.getInstanceByDom(dom); } catch (e) {}
  if (!inst) {
    const fk = Object.keys(dom).find((k) => k.startsWith('__reactFiber'));
    let fiber = fk ? dom[fk] : null;
    while (fiber && !inst) {
      if (fiber.stateNode?.echarts) {
        try { inst = fiber.stateNode.echarts.getInstanceByDom(dom); } catch (e) {}
        if (!inst && fiber.stateNode.echarts.getOption) inst = fiber.stateNode.echarts;
      }
      fiber = fiber.child || fiber.sibling || fiber.return;
    }
  }
  if (inst?.getOption) insts.push({dom, inst});
});
```

## Deriving the point per chart family

| Family | Option shape | Click point |
|---|---|---|
| Vertical bars | category xAxis, value yAxis, `series[i].data = [number, …]` | `px = convertToPixel({xAxisIndex:0}, dataIndex)`; `py = convertToPixel({yAxisIndex:0}, value/2)` |
| Horizontal timeline / Gantt (custom series) | `series[i].type='custom'`, `value=[rowIndex, startMs, endMs, …]`, `yAxis category` = rows, `xAxis time` | `px = convertToPixel({xAxisIndex:0}, startMs + (endMs-startMs)/2)`; `py = convertToPixel({yAxisIndex:0}, rowIndex)` |
| Line / scatter | category or time xAxis | convert the data point's own x and y |

```js
const r = dom.getBoundingClientRect();
return {found: true, pageX: Math.round(r.left + px), pageY: Math.round(r.top + py)};
```

## Clicking an axis LABEL (a second, distinct entry)

A chart can expose more than one entry on the same data row, and they lead to
different destinations. Decide from the case's POST-CONDITION which one it needs,
because the two differ only by x: on a horizontal timeline the entity LABEL (in
the axis column, left of the plot) drills to the next-level timeline, while the
row's DATA BAND (inside the plot) opens that cycle's detail view. Clicking the
wrong one is a "successful" click that fails the business predicate.

The label is chart-drawn text, so derive its box from the zrender display list
instead of a screenshot:

```js
const list = inst.getZr().storage.getDisplayList(true) || [];
let gridX = null;
try { gridX = inst.getModel().getComponent('grid').coordinateSystem.getRect().x; } catch (e) {}
const norm = (s) => String(s || '').replace(/[…\s]+$/, '').trim();
const cands = [];
for (const el of list) {
  const t = el && el.style ? el.style.text : null;
  if (typeof t !== 'string' || !t.trim()) continue;
  const nt = norm(t);
  if (!(nt === label || (nt.length >= 4 && label.startsWith(nt)))) continue;
  const rect = el.getBoundingRect().clone();
  if (el.transform) rect.applyTransform(el.transform); // local -> canvas coords
  const cx = rect.x + rect.width / 2;
  if (gridX != null && cx >= gridX - 2) continue;       // keep the axis column only
  cands.push({text: t, x: cx, y: rect.y + rect.height / 2, len: nt.length});
}
// pick the LONGEST matching text, then page point = canvas rect + centre
```

Reasons the two guards matter: a long label is frequently truncated with an
ellipsis, so match by prefix and prefer the longest match; and the
axis-column-only filter (`cx < gridX`) stops a series label or tooltip text from
winning.

## When the mark is too thin to hit: fire the chart's own click

A bar chart with hundreds of categories squeezes each bar to 1-2 px, and a line
series has no filled body at all. No mouse coordinate lands on such a mark
reliably (`convertToPixel` gives the right column, but the neighbouring bar is
2 px away), and zooming first makes the run slow and stateful. When the case only
needs the chart's click CALLBACK — a drill that takes the data item — trigger the
click through zrender with the mark itself as `target`:

```js
const zr = inst.getZr();
const g = inst.getModel().getComponent('grid').coordinateSystem.getRect();
const cands = [];
zr.storage.getDisplayList().forEach(e => {
  const br = e.getBoundingRect && e.getBoundingRect();
  if (!br || br.height < 8) return;                  // marks only, not axis ticks
  if (br.x + br.width < g.x || br.x > g.x + g.width) return;
  if (br.y + br.height < g.y || br.y > g.y + g.height) return;
  cands.push({e, br});
});
const {e: el, br} = cands[pick];
const x = br.x + br.width / 2, y = br.y + br.height / 2;
zr.trigger('click', {zrX: x, zrY: y, offsetX: x, offsetY: y,
                     target: el, topTarget: el,
                     preventDefault() {}, stopPropagation() {},
                     stopImmediatePropagation() {}});
```

The event object must be complete: zrender resolves the series/data index FROM
`target`, and the no-op methods exist because the app's handler may call them.
Keep a real `page.mouse.click` on the same point as the fallback for charts whose
marks are large enough to hit.

## Chart-drawn TEXT lives in the option, not the DOM

An ECharts `title` component is painted on the canvas — no element carries the
text, so `query_selector` / `inner_text` return nothing and the case reads as "the
title is missing". Read `inst.getOption().title[0].text` (the same rule already
applies to axis/series labels above). Titles built by concatenation often carry no
separators between fields, so assert by substring and do not split them into a
dict.

After a drill the title usually belongs to a DIFFERENT canvas instance than the
one you clicked — the overview chart stays mounted while the detail chart mounts
beside it, so reading the instance you clicked returns an empty title. Enumerate
every canvas, collect each one's `title[0].text`, and keep the one that matches
the expected content keyword:

```js
const out = [];
document.querySelectorAll('canvas').forEach(cv => {
  const inst = instanceFrom(cv);          // walk up parents, bounded depth
  const t = inst?.getOption()?.title?.[0]?.text || '';
  if (t && t.includes(KEYWORD)) out.push(t);
});
return out[0] || '';
```

Picking `instance[0]` or "the instance the case just clicked" is the wrong
default here and reports a present title as missing.

## Switching chart family when the control has no accessible name

A view that renders the same data as several chart families (columns, log,
grouped-by-entity, grid, timeline) often ships an icon-only toolbar: `<div>`
children carrying a glyph, no `role`/`aria-label`/`title`, no stable class, and
nothing reachable by `get_by_role`. A `<button>` sweep finds none of them.

Locate by the glyph text INSIDE the toolbar container, then click its centre:

```js
const bar = document.querySelector('.view-right-toolbar');
for (const el of bar.querySelectorAll('*')) {
  if (el.children.length > 1) continue;                  // leaf only
  if ((el.innerText || '').trim() !== glyph) continue;
  const b = el.getBoundingClientRect();
  if (b.width < 4) continue;
  return {x: Math.round(b.x + b.width / 2), y: Math.round(b.y + b.height / 2)};
}
```

Then `page.mouse.click(x, y)` and re-read the option to confirm the family really
changed (series type, axis type) before sampling anything — a click on the wrong
sibling leaves the previous chart on screen and every later read is about the
wrong family. Do not derive the glyph from a screenshot; dump the toolbar's leaf
texts once and map them to families in the View Object.

## Pitfalls

- Do NOT judge a drill by the URL. An SPA drill keeps the same URL and mounts the
  next view in place, so "URL unchanged" is not "the click missed" — assert the
  post-condition instead (the new view's tab, its title). Concluding the click
  failed here sends you back to re-deriving coordinates that were already right.
- Do NOT judge a drill by the count of `canvas` elements either: a view that
  replaces its chart in place keeps one canvas, so `canvas_count` before/after is
  identical on a successful drill too.
- Do NOT zoom the chart first. A legacy wheel-zoom (Ctrl + repeated wheel to
  500%) before grounding is unnecessary with instance coordinates and makes the
  run slow and stateful; drop it when adding the deterministic path.
- The vision model cannot tell a data mark from its label on a dense horizontal
  chart: whatever the prompt says about "the data bar, not the axis text", it
  tends to return the left label strip (`x1_ratio≈0.03 → x2_ratio≈0.12`). And a
  correctly-returned row band can still miss, because its centre is empty space
  between the real segments — the mark occupies only part of the band. This is a
  statement about the MARK's own interaction, not a claim that the label is
  unclickable: the label may be its own entry (see "Clicking an axis LABEL").
- Reach the instance from the ELEMENT's react fiber, not a global: apps that do
  not expose `window.echarts` still keep the instance on the fiber.
- Build prompt templates with ESCAPED braces when they contain literal JSON: a
  `str.format()`-ed template carrying `{"found": true}` raises
  `KeyError: '"found"'`. Write `{{"found": true}}`, or concatenate instead of
  formatting.
- The element's `getBoundingClientRect()` uses viewport coordinates and
  `convertToPixel` returns coordinates inside the chart canvas, so page point =
  rect left/top + instance pixel; verify with the click landing on the mark, not
  merely "no exception".
- Wait for the chart to have data before deriving a point (a view entered before
  its period/prerequisite is selected has no series data at all) — a missing
  prerequisite looks exactly like a broken chart helper.
- Derive the point only AFTER the pointer has left any hover-revealed overlay, and
  read the rect at that moment. A sidebar/panel expanded under the pointer stays
  open over the plot (or keeps the layout animating), so a point computed while it
  is open is stale and the click lands on the overlay rather than the mark. Move
  the pointer to a neutral spot inside the content, wait for the collapse, then
  compute and click — and put that step in the shared Page Object beside the chart
  helper so every chart case inherits it.

## Probe before prompting

Write a throwaway case that navigates to the view and dumps `getOption()` (series
`type`, `data.length`, first item), the DOM text of the container, and the
computed candidate point; read it, then DELETE the probe. Never guess a chart's
shape or family from a screenshot — and never leave the probe in `cases/`, where
the next full-suite run collects it.
