import test from "node:test";
import assert from "node:assert/strict";
import { renderStripHtml, stripShellHtml } from "../../../../scripts/omi_board/web/board/components/strip.js";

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

test("strip renders the idle two-item board exactly as before", () => {
  const { hinfo, body } = renderStripHtml(snap, { nowMs: 0, closed: false });
  assert.equal(hinfo, "\n      <span class=\"ttl\">Squad \u00b7 0 in flight</span>\n      <span class=\"agents\"><span class=\"chip faint\">idle</span></span>\n      <span class=\"faint\">queue \u2014</span>\n      <span class=\"faint\">today $0.00 \u00b7 total $0.00</span>\n      <span class=\"progress\"><span class=\"bar\"><i style=\"width:0%\"></i></span><span class=\"txt\">0 / 1 done</span></span>");
  assert.equal(body, "<div class=\"idle\">Squad is idle</div>");
});

test("a skipped review step renders dimmed with its title and no agent row", () => {
  // Catches: a low risk task showing Review done (check mark) instead of skipped.
  const item = it("OMI-3", { status: "in_review", stage: "merging", risk: "low",
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z", merging: "2026-12-05T10:20:00Z" },
    agents: { engineer: { slot: "engineer", model: "sonnet", effort: "medium", outcome: "pass" }, review: null } });
  const snap2 = { ...snap, items: [it("OMI-1", { kind: "epic", title: "Epic one" }), item] };
  const { body } = renderStripHtml(snap2, { nowMs: Date.parse("2026-12-05T10:25:00Z") });
  assert.match(body, /class="step skipped"/);
  assert.match(body, /title="low risk: no review"/);
  assert.match(body, /Review/);
  assert.match(body, /not needed/);
  assert.doesNotMatch(body, /class="chip"><span class="chip-slot">script<\/span>/);
});

test("a rechecking item renders Merge · re-check", () => {
  // Catches: a re-check shown as Gate instead of Merge.
  const item = it("OMI-4", { status: "in_review", stage: "gate", rechecking: true, risk: "medium",
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z", review: "2026-12-05T10:12:00Z", merging: "2026-12-05T10:20:00Z" } });
  const snap2 = { ...snap, items: [it("OMI-1", { kind: "epic", title: "Epic one" }), item] };
  const { body } = renderStripHtml(snap2, { nowMs: Date.parse("2026-12-05T10:25:00Z") });
  assert.match(body, /Merge · re-check/);
  assert.doesNotMatch(body, /Merge · in queue/);
});

test("stripShellHtml is the squad bar shell with the chevron toggle", () => {
  const html = stripShellHtml();
  assert.match(html, /id="squad-tog"/);
  assert.match(html, /id="squad-body"/);
  assert.match(html, /class="hinfo"/);
});
