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

test("hierarchy renders a two-item board with the parent pill and bar", () => {
  const collapsed = { choice: new Map(), shown: new Map() };
  const html = renderHierarchy(snap.items, snap, collapsed);
  assert.equal(html, "<div class=\"htable\"><div class=\"hrow head\"><span></span><span>Key</span><span>Title</span><span>Status</span><span>Risk</span><span>Slot</span><span>Milestone</span><span style=\"text-align:right\">Cost</span></div><div class=\"hbody\"><div class=\"hrow feature item epic  \" data-key=\"OMI-1\">\n      <button class=\"chev\" data-toggle=\"OMI-1\" aria-label=\"Collapse\"><svg class=\"i\" viewBox=\"0 0 24 24\"><path d=\"m6 9 6 6 6-6\"/></svg></button>\n      <span class=\"mono muted\">OMI-1</span>\n      <span class=\"title\"><span class=\"kind epic\" title=\"epic\"><svg class=\"i\" viewBox=\"0 0 24 24\"><path d=\"m3 20 6.5-11 4 6.5 2.5-4 5 8.5z\"/><path d=\"M9.5 9V3l4 2-4 2\"/></svg></span><span class=\"t\"><span class=\"ktag epic\">Epic</span>Epic one</span></span>\n      <span><span class=\"pill s-ready \" title=\"Ready: 1\"><span class=\"d\"></span>Ready</span></span>\n      <span class=\"pbar\" role=\"img\" aria-label=\"0 of 1 tasks done\" title=\"0 of 1 tasks done\"><span class=\"ptrack\"><span class=\"pseg pkids\"><i class=\"pfull\" style=\"width:0%\"></i><i class=\"ppart\" style=\"width:0%\"></i></span></span><span class=\"ptxt\">0/1</span></span>\n      <span class=\"muted\"><svg class=\"i\" viewBox=\"0 0 24 24\" style=\"width:13px;height:13px\"><path d=\"M5 21V4h11l-1.5 4L16 12H5\"/></svg> M1</span>\n      <span class=\"num\">$0.00</span></div><div class=\"hrow item child d1\" data-key=\"OMI-2\">\n    <span></span><span class=\"mono muted\">OMI-2</span>\n    <span class=\"title\"><span class=\"kind task\" title=\"task\"><svg class=\"i\" viewBox=\"0 0 24 24\"><circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"m8.5 12 2.5 2.5 4.5-5\"/></svg></span><span class=\"t\"><span class=\"ktag task\">Task</span>Fix bug</span></span>\n    <span><span class=\"pill s-ready \"><span class=\"d\"></span>Ready</span></span>\n    <span><span class=\"faint\">low</span></span>\n    <span></span>\n    <span class=\"muted\">M1</span><span class=\"num\">$0.00</span></div></div></div>");
});

test("hierarchy groups an orphan task under No epic", () => {
  const orphanSnap = { ...snap, items: [...snap.items, it("OMI-3", { title: "Orphan", parent: null })] };
  const html = renderHierarchy(orphanSnap.items, orphanSnap, { choice: new Map(), shown: new Map() });
  assert.match(html, /No epic/);
  assert.match(html, /data-toggle="~no-epic"/);
  assert.match(html, /OMI-3/);
  assert.match(html, /Orphan/);
});

const kids = (parent, n, o = {}) => Array.from({ length: n }, (_, i) =>
  it(`${parent}-${i + 1}`, { parent, ...o }));
const protoItems = [
  it("OMI-40", { kind: "epic", title: "Accounts and quota", status: "in_progress" }),
  it("OMI-682", { kind: "feature", parent: "OMI-40", title: "OpenCode Go plan support", status: "in_qc", has_plan: true, plan_review: { state: "clean", findings: 0 } }),
  it("OMI-689", { kind: "change", parent: "OMI-40", title: "Hardening 14", status: "in_progress", has_plan: true }),
  it("OMI-695", { kind: "change", parent: "OMI-40", title: "Hardening 15", status: "in_review", has_plan: true, plan_review: { state: "open", findings: 2 } }),
  it("OMI-600", { kind: "feature", parent: "OMI-40", title: "Quota view on the board", status: "done", has_plan: true }),
  it("OMI-703", { kind: "feature", title: "Board work items", has_plan: true }),
  it("OMI-720", { kind: "feature", title: "Shared board", waits_for: ["OMI-703"], has_plan: true }),
  ...kids("OMI-682", 6, { status: "done" }),
  it("OMI-690", { parent: "OMI-689", status: "done" }),
  it("OMI-645", { parent: "OMI-689", status: "done", kind: "bug" }),
  it("OMI-691", { parent: "OMI-689", status: "in_progress" }),
  it("OMI-693", { parent: "OMI-689", status: "blocked" }),
  it("OMI-692", { parent: "OMI-689", waits_for: ["OMI-691"] }),
  ...kids("OMI-695", 4, { status: "done" }),
  ...kids("OMI-600", 7, { status: "done" }),
  ...kids("OMI-703", 3, {}),
  ...kids("OMI-703", 5, { waits_for: ["OMI-691"] }),
  ...kids("OMI-720", 6, { waits_for: ["OMI-703"] }),
];
const protoSnap = { ...snap, items: protoItems };
const row = (html, key) => {
  const at = html.indexOf(`data-key="${key}"`);
  assert.ok(at > 0, `row for ${key}`);
  return html.slice(html.lastIndexOf("<div", at), html.indexOf("</div>", at) + 6);
};

test("each parent of the prototype's table has the same pill, text and bar aria-label", () => {
  const html = renderHierarchy(protoSnap.items, protoSnap, { choice: new Map(), shown: new Map() });
  const expected = [
    ["OMI-40", "s-in_progress", "In progress", "In progress: 1 · In review: 1 · In QC: 1 · Done: 1", "1 of 4 tasks done, 3 in progress", "1/4"],
    ["OMI-682", "s-in_qc", "In QC", "Tasks: 6 of 6 done · Plan review: finished · QC: running", "6 of 6 tasks done; plan review finished; quality control running", "6/6"],
    ["OMI-689", "s-in_progress", "In progress", "Blocked: 1 · In progress: 1 · Waiting: 1 · Done: 2", "2 of 5 tasks done, 1 in progress; plan review to come; quality control to come", "2/5"],
    ["OMI-695", "s-in_review", "In review", "Tasks: 4 of 4 done · Plan review: 2 open findings · QC: to come", "4 of 4 tasks done; plan review running; quality control to come", "4/4"],
    ["OMI-600", "s-done", "Done", "Tasks: 7 of 7 done · Plan review: finished · QC: passed", "7 of 7 tasks done; plan review finished; quality control passed", "7/7"],
    ["OMI-703", "s-ready", "Ready", "Waiting: 5 · Ready: 3", "0 of 8 tasks done; plan review to come; quality control to come", "0/8"],
    ["OMI-720", "s-dep", "Waiting", "Waits for: OMI-703 (Ready)", "0 of 6 tasks done; plan review to come; quality control to come", "0/6"],
  ];
  for (const [key, cls, label, tip, words, txt] of expected) {
    const r = row(html, key);
    assert.match(r, new RegExp(`class="pill ${cls} " title="${tip.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}"`), key);
    assert.ok(r.includes(`<span class="d"></span>${label}</span>`), `${key} pill text`);
    assert.ok(r.includes(`role="img" aria-label="${words}" title="${words}"`), `${key} aria-label`);
    assert.ok(r.includes(`<span class="ptxt">${txt}</span>`), `${key} text`);
  }
});

test("a parent with no children has a pill and no bar", () => {
  const items = [it("OMI-1", { kind: "epic", title: "Epic one" })];
  const html = renderHierarchy(items, { ...snap, items }, { choice: new Map(), shown: new Map() });
  const r = row(html, "OMI-1");
  assert.match(r, /class="pill s-ready "/);
  assert.doesNotMatch(r, /pbar/);
});

test("a title with <b> is escaped in the row and in the pill tooltip", () => {
  const items = [
    it("P", { kind: "feature", title: "<b>Bold</b>", waits_for: ["<b>OMI-9</b>"] }),
    it("<b>OMI-9</b>", { status: "in_progress" }),
  ];
  const html = renderHierarchy(items, { ...snap, items }, { choice: new Map(), shown: new Map() });
  assert.match(html, /&lt;b&gt;Bold&lt;\/b&gt;/);
  assert.match(html, /title="Waits for: &lt;b&gt;OMI-9&lt;\/b&gt; \(In progress\)"/);
  assert.doesNotMatch(html, /<b>/);
});

test("a group is a container one level under its feature and its own cost stays counted", () => {
  const items = [
    it("OMI-1", { kind: "feature", title: "Feature one" }),
    it("OMI-5", { parent: "OMI-1", title: "The group", sub_tasks: ["OMI-6"], cost_usd: 1.25 }),
    it("OMI-6", { parent: "OMI-5", title: "Sub one", cost_usd: 2.5 }),
    it("OMI-7", { parent: "OMI-1", title: "Plain task", cost_usd: 0.75 }),
  ];
  const html = renderHierarchy(items, { ...snap, items }, { choice: new Map(), shown: new Map() });
  assert.match(row(html, "OMI-5"), /class="hrow feature item task child d2\s*"/);
  assert.match(row(html, "OMI-5"), /data-toggle="OMI-5"/);
  assert.match(row(html, "OMI-6"), /class="hrow item child d3"/);
  assert.match(row(html, "OMI-7"), /class="hrow item child d2"/);
  assert.match(row(html, "OMI-1"), /<span class="num">\$4\.50<\/span>/);
  assert.match(row(html, "OMI-5"), /<span class="num">\$3\.75<\/span>/);
});
