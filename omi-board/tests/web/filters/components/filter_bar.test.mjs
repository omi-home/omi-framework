import test from "node:test";
import assert from "node:assert/strict";
import { filterBarHtml, onFilterEvent } from "../../../../scripts/omi_board/web/filters/components/filter_bar.js";
import { emptyFilter } from "../../../../scripts/omi_board/web/filters/model/filters.js";

const mem = (init = {}) => ({ d: { ...init }, getItem(k) { return this.d[k] ?? null; }, setItem(k, v) { this.d[k] = v; } });
const opts = { milestone: ["M1"], kind: [["task", "Task"]], priority: ["p0"], risk: ["high"], status: [["todo", "Todo"]], storage: mem() };

test("filterBarHtml shows the count and the field dropdowns", () => {
  const st = { filter: emptyFilter("kanban"), current: null, open: null };
  const html = filterBarHtml("kanban", st, opts, 3, 10);
  assert.match(html, /3 \/ 10 items/);
  assert.match(html, /data-open="milestone"/);
  assert.match(html, /data-f="kind" value="task"/);
  assert.doesNotMatch(html, /class="clear"/);
});

test("filterBarHtml renders an active chip and the clear button", () => {
  const st = { filter: { ...emptyFilter("kanban"), risk: ["high"] }, current: null, open: null };
  const html = filterBarHtml("kanban", st, opts, 1, 10);
  assert.match(html, /class="clear"/);
  assert.match(html, /Risk: <b>high<\/b>/);
  assert.match(html, /data-rm="risk\|high"/);
});

test("onFilterEvent toggles a dropdown and closes it on Escape", () => {
  const st = { filter: emptyFilter("kanban"), current: null, open: null };
  const click = { type: "click", target: { closest: (s) => (s === "[data-open]" ? { dataset: { open: "kind" } } : null) } };
  assert.equal(onFilterEvent(click, "kanban", st, mem()), true);
  assert.equal(st.open, "kind");
  assert.equal(onFilterEvent({ type: "keydown", key: "Escape" }, "kanban", st, mem()), true);
  assert.equal(st.open, null);
});

test("applying a saved filter with todo selects ready and waiting", () => {
  const storage = mem({ "omi-board.hfilters": JSON.stringify([{ name: "Old", filter: { status: ["todo", "todo"] } }]) });
  const st = { filter: emptyFilter("hierarchy"), current: null, open: "saved" };
  const click = { type: "click", target: { closest: (s) => (s === "[data-apply]" ? { dataset: { apply: "Old" } } : null) } };
  assert.equal(onFilterEvent(click, "hierarchy", st, storage), true);
  assert.deepEqual(st.filter.status, ["ready", "waiting"]);
});
