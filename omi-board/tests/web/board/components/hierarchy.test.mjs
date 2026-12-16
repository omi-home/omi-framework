import test from "node:test";
import assert from "node:assert/strict";
import { renderHierarchy } from "../../../../scripts/omi_board/web/board/components/hierarchy.js";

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

test("hierarchy renders a two-item board exactly as before", () => {
  const collapsed = { choice: new Map(), shown: new Map() };
  const html = renderHierarchy(snap.items, snap, collapsed);
  assert.equal(html, "<div class=\"htable\"><div class=\"hrow head\"><span></span><span>Key</span><span>Title</span><span>Status</span><span>Risk</span><span>Slot</span><span>Milestone</span><span style=\"text-align:right\">Cost</span></div><div class=\"hbody\"><div class=\"hrow feature item epic  \" data-key=\"OMI-1\">\n      <button class=\"chev\" data-toggle=\"OMI-1\" aria-label=\"Collapse\"><svg class=\"i\" viewBox=\"0 0 24 24\"><path d=\"m6 9 6 6 6-6\"/></svg></button>\n      <span class=\"mono muted\">OMI-1</span>\n      <span class=\"title\"><span class=\"kind epic\" title=\"epic\"><svg class=\"i\" viewBox=\"0 0 24 24\"><path d=\"m3 20 6.5-11 4 6.5 2.5-4 5 8.5z\"/><path d=\"M9.5 9V3l4 2-4 2\"/></svg></span><span class=\"t\"><span class=\"ktag epic\">Epic</span>Epic one</span></span>\n      <span class=\"progress\"><span class=\"bar\"><i data-w=\"0\" style=\"width:0\"></i></span><span class=\"txt\">0/1</span></span>\n      <span></span><span></span><span class=\"muted\"><svg class=\"i\" viewBox=\"0 0 24 24\" style=\"width:13px;height:13px\"><path d=\"M5 21V4h11l-1.5 4L16 12H5\"/></svg> M1</span>\n      <span class=\"num\">$0.00</span></div><div class=\"hrow item child d1\" data-key=\"OMI-2\">\n    <span></span><span class=\"mono muted\">OMI-2</span>\n    <span class=\"title\"><span class=\"kind task\" title=\"task\"><svg class=\"i\" viewBox=\"0 0 24 24\"><circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"m8.5 12 2.5 2.5 4.5-5\"/></svg></span><span class=\"t\"><span class=\"ktag task\">Task</span>Fix bug</span></span>\n    <span><span class=\"pill s-todo \"><span class=\"d\"></span>Todo</span></span>\n    <span><span class=\"faint\">low</span></span>\n    <span></span>\n    <span class=\"muted\">M1</span><span class=\"num\">$0.00</span></div></div></div>");
});

test("hierarchy groups an orphan task under No epic", () => {
  const orphanSnap = { ...snap, items: [...snap.items, it("OMI-3", { title: "Orphan", parent: null })] };
  const html = renderHierarchy(orphanSnap.items, orphanSnap, { choice: new Map(), shown: new Map() });
  assert.match(html, /No epic/);
  assert.match(html, /data-toggle="~no-epic"/);
  assert.match(html, /OMI-3/);
  assert.match(html, /Orphan/);
});
