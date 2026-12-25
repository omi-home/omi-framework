import test from "node:test";
import assert from "node:assert/strict";
import { renderKanban } from "../../../../scripts/omi_board/web/board/components/kanban.js";

const it = (key, o = {}) => ({
  key, kind: "task", parent: null, status: "todo", stage: null, assignee: null, stage_since: null,
  milestone: "M1", repo: "r", title: key, trail: {}, reworks: {}, agents: { engineer: null, review: null },
  open_findings: 0, risk: null, ...o,
});
const snap = {
  items: [
    it("OMI-1", { kind: "epic", title: "Epic one" }),
    it("OMI-2", { title: "Fix bug", parent: "OMI-1" }),
  ],
  milestones: [{ name: "M1" }], events: [], queue: [], totals: { today_cost_usd: 0, cost_usd: 0 }, project: "demo",
};
const state = { view: "hierarchy", repo: null, text: "", doc: null, ver: null, diff: false, dkind: null, dstatus: null, frepo: null, fsev: null };

test("a stopped card has no active class, the pill ends with stopped and its clock stands still", () => {
  // Catches: a dead task keeping the running glow and a ticking clock.
  const item = it("OMI-Stop", { status: "in_progress", stage: "running", stage_since: "2026-12-24T14:00:00Z", live: { state: "working", at: "2026-12-24T14:14:00Z" } });
  const s = { ...snap, items: [it("OMI-1", { kind: "epic", title: "Epic one" }), item] };
  const html = renderKanban(s.items, s, { view: "kanban", repo: null, text: "", doc: null, ver: null, diff: false, dkind: null, dstatus: null, frepo: null, fsev: null });
  const seg = html.slice(html.indexOf('data-key="OMI-Stop"') - 60);
  assert.match(seg, /class="card "/);
  assert.doesNotMatch(seg, /class="card active"/);
  assert.match(seg, /· stopped/);
  assert.doesNotMatch(seg.slice(0, 1200), /data-since/);
  const liveHtml = renderKanban([it("OMI-Live", { status: "in_progress", stage: "running", stage_since: "2026-12-24T14:00:00Z", live: { state: "working", at: new Date().toISOString() } })], { items: [it("OMI-Live", { status: "in_progress", stage: "running", stage_since: "2026-12-24T14:00:00Z", live: { state: "working", at: new Date().toISOString() } })] }, {});
  assert.match(liveHtml, /class="card active"/);
});

test("kanban renders a two-item board exactly as before", () => {
  const html = renderKanban(snap.items, snap, state);
  assert.equal(html, "<div class=\"board\">\n    <section class=\"col todo\" style=\"--c:var(--st-todo)\">\n      <header><span class=\"d\"></span>Todo<span class=\"count\">1</span></header>\n      <div class=\"cards\"><article class=\"card \" style=\"--c:var(--accent)\" data-key=\"OMI-2\" tabindex=\"0\">\n      <div class=\"top\"><span class=\"kind task\" title=\"task\"><svg class=\"i\" viewBox=\"0 0 24 24\"><circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"m8.5 12 2.5 2.5 4.5-5\"/></svg></span><span class=\"mono\">OMI-2</span></div>\n      <div class=\"ttl\"><span class=\"ktag task\">Task</span>Fix bug</div>\n      <div class=\"parent\"><svg class=\"i\" viewBox=\"0 0 24 24\"><path d=\"m3 20 6.5-11 4 6.5 2.5-4 5 8.5z\"/><path d=\"M9.5 9V3l4 2-4 2\"/></svg>Epic one</div>\n      <div class=\"foot\">\n        \n        <span class=\"sp\">\n        \n        <span>$0.00</span></span></div></article></div></section>\n    <section class=\"col in_progress\" style=\"--c:var(--st-progress)\">\n      <header><span class=\"d\"></span>In progress<span class=\"count\">0</span></header>\n      <div class=\"cards\"><div class=\"empty\">Nothing here</div></div></section>\n    <section class=\"col in_review\" style=\"--c:var(--st-review)\">\n      <header><span class=\"d\"></span>In review<span class=\"count\">0</span></header>\n      <div class=\"cards\"><div class=\"empty\">Nothing here</div></div></section>\n    <section class=\"col blocked\" style=\"--c:var(--st-blocked)\">\n      <header><span class=\"d\"></span>Blocked<span class=\"count\">0</span></header>\n      <div class=\"cards\"><div class=\"empty\">Nothing here</div></div></section></div>");
});
