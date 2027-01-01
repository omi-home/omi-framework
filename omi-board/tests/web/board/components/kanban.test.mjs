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
  const item = it("OMI-Stop", { status: "in_progress", stage: "running", assignee: "eng-9", stage_since: "2026-12-24T14:00:00Z", live: { state: "working", at: "2026-12-24T14:14:00Z" } });
  const s = { ...snap, items: [it("OMI-1", { kind: "epic", title: "Epic one" }), item] };
  const nowMs = Date.parse("2026-12-24T14:20:00Z");
  const html = renderKanban(s.items, s, { view: "kanban", repo: null, text: "", doc: null, ver: null, diff: false, dkind: null, dstatus: null, frepo: null, fsev: null }, nowMs);
  const seg = html.slice(html.indexOf('data-key="OMI-Stop"') - 60);
  assert.match(seg, /class="card "/);
  assert.doesNotMatch(seg, /class="card active"/);
  assert.match(seg, /· stopped/);
  assert.match(seg, /eng-9/);
  assert.doesNotMatch(seg.slice(0, 1200), /data-since/);
  const liveItem = it("OMI-Live", { status: "in_progress", stage: "running", stage_since: "2026-12-24T14:00:00Z", live: { state: "working", at: "2026-12-24T14:19:45Z" } });
  const liveHtml = renderKanban([liveItem], { items: [liveItem] }, {}, nowMs);
  assert.match(liveHtml, /class="card active"/);
});

test("kanban renders a two-item board exactly as before", () => {
  const html = renderKanban(snap.items, snap, state);
  assert.equal(html, "<div class=\"board five\">\n    <section class=\"col ready\" style=\"--c:var(--st-ready)\">\n      <header><span class=\"d\"></span>Ready<span class=\"count\">1</span></header>\n      <div class=\"cards\"><article class=\"card \" style=\"--c:var(--accent)\" data-key=\"OMI-2\" tabindex=\"0\">\n      <div class=\"top\"><span class=\"kind task\" title=\"task\"><svg class=\"i\" viewBox=\"0 0 24 24\"><circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"m8.5 12 2.5 2.5 4.5-5\"/></svg></span><span class=\"mono\">OMI-2</span></div>\n      <div class=\"ttl\"><span class=\"ktag task\">Task</span>Fix bug</div>\n      <div class=\"parent\"><svg class=\"i\" viewBox=\"0 0 24 24\"><path d=\"m3 20 6.5-11 4 6.5 2.5-4 5 8.5z\"/><path d=\"M9.5 9V3l4 2-4 2\"/></svg>Epic one</div>\n      <div class=\"foot\">\n        \n        <span class=\"sp\">\n        \n        <span>$0.00</span></span></div></article></div></section>\n    <section class=\"col dep\" style=\"--c:var(--st-dep)\">\n      <header><span class=\"d\"></span>Waiting<span class=\"count\">0</span></header>\n      <div class=\"cards\"><div class=\"empty\">Nothing here</div></div></section>\n    <section class=\"col in_progress\" style=\"--c:var(--st-progress)\">\n      <header><span class=\"d\"></span>In progress<span class=\"count\">0</span></header>\n      <div class=\"cards\"><div class=\"empty\">Nothing here</div></div></section>\n    <section class=\"col in_review\" style=\"--c:var(--st-review)\">\n      <header><span class=\"d\"></span>In review<span class=\"count\">0</span></header>\n      <div class=\"cards\"><div class=\"empty\">Nothing here</div></div></section>\n    <section class=\"col blocked\" style=\"--c:var(--st-blocked)\">\n      <header><span class=\"d\"></span>Blocked<span class=\"count\">0</span></header>\n      <div class=\"cards\"><div class=\"empty\">Nothing here</div></div></section></div>");
});

test("a waiting card names its first dependency and how many others wait", () => {
  const one = it("OMI-2", { waits_for: ["OMI-1"] });
  const three = it("OMI-3", { waits_for: ["OMI-1", "OMI-4", "OMI-5"] });
  const s = { ...snap, items: [one, three] };
  const html = renderKanban(s.items, s, state);
  const waiting = html.slice(html.indexOf('class="col dep"'), html.indexOf('class="col in_progress"'));
  assert.match(waiting, /data-key="OMI-2"/);
  assert.match(waiting, /data-key="OMI-3"/);
  assert.match(waiting, /waits for <b>OMI-1<\/b>/);
  assert.match(waiting, /waits for <b>OMI-1 \+2<\/b>/);
});

test("a blocked card and a task at stage waiting carry the needs main badge", () => {
  const blocked = it("OMI-4", { status: "blocked" });
  const parked = it("OMI-5", { status: "in_review", stage: "waiting", stage_before: "review" });
  const html = renderKanban([blocked, parked], { items: [blocked, parked] }, state);
  for (const key of ["OMI-4", "OMI-5"]) {
    const start = html.indexOf(`data-key="${key}"`);
    const end = html.indexOf("</article>", start);
    assert.match(html.slice(start, end), /<span class="badge needs-main">needs main<\/span>/);
  }
});

test("a waiting card shows how long it has been waiting for main", () => {
  const since = new Date(Date.now() - 12 * 60000).toISOString();
  const parked = it("OMI-5", { status: "in_review", stage: "waiting", stage_before: "review", stage_since: since });
  const html = renderKanban([parked], { items: [parked] }, state);
  const card = html.slice(html.indexOf(`data-key="OMI-5"`), html.indexOf("</article>"));
  assert.match(card, /<span class="badge needs-main">needs main<\/span>/);
  assert.match(card, new RegExp(`data-since="${since}"`));
  assert.match(card, /> 12m<\/span>/);
});

test("a sub-task card names its group's key before the group's title, and the group has no card", () => {
  const feature = it("OMI-1", { kind: "feature", title: "Feature one" });
  const group = it("OMI-5", { parent: "OMI-1", title: "Group title", sub_tasks: ["OMI-6"] });
  const sub = it("OMI-6", { parent: "OMI-5", title: "Sub one" });
  const plain = it("OMI-7", { parent: "OMI-1", title: "Plain task" });
  const items = [feature, group, sub, plain];
  const html = renderKanban(items, { items }, state);
  assert.equal(html.includes('data-key="OMI-5"'), false);
  assert.match(html, /<div class="parent"><span class="mono">OMI-5<\/span> /);
  assert.match(html, /<span class="mono">OMI-5<\/span> [^<]*<svg[^>]*>[\s\S]*?Group title<\/div>/);
  const start = html.indexOf('data-key="OMI-6"');
  const card = html.slice(start, html.indexOf("</article>", start));
  assert.match(card, /<div class="parent"><span class="mono">OMI-5<\/span> /);
  assert.match(card, /Group title<\/div>/);
  const plainStart = html.indexOf('data-key="OMI-7"');
  const plainCard = html.slice(plainStart, html.indexOf("</article>", plainStart));
  const plainParent = plainCard.slice(plainCard.indexOf('<div class="parent">'), plainCard.indexOf("</div>", plainCard.indexOf('<div class="parent">')));
  assert.doesNotMatch(plainParent, /class="mono"/);
});
