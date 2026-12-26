import test from "node:test";
import assert from "node:assert/strict";
import { tipHtml } from "../../../../scripts/omi_board/web/board/components/tooltip.js";

const it = (key, o = {}) => ({
  key, kind: "task", parent: null, status: "todo", stage: null, assignee: null, stage_since: null,
  milestone: "M1", repo: "r", title: key, trail: {}, reworks: {}, agents: { engineer: null, review: null }, ...o,
});

test("tipHtml of a stopped item holds its Reason and Hint rows", () => {
  const nowMs = Date.parse("2026-12-24T14:20:00Z");
  const item = it("OMI-Stop", { status: "in_progress", stage: "running", stage_since: "2026-12-24T14:00:00Z",
    agents: { engineer: { slot: "eng-1", profile: "p1", model: "claude-sonnet-5-5", effort: "medium", harness: "claudecode", account: "acc", outcome: "running" }, review: null },
    live: { state: "working", at: "2026-12-24T14:14:00Z" } });
  const html = tipHtml({ items: [item] }, { dataset: { tip: "OMI-Stop" } }, nowMs);
  assert.match(html, /OMI-Stop · Engineer · stopped/);
  assert.match(html, /<dt>Reason<\/dt><dd>no live squad command since /);
  assert.match(html, /<dt>Hint<\/dt><dd>omi_squad\.py status shows how to resume<\/dd>/);
  assert.doesNotMatch(html, /<dt>Elapsed<\/dt>/);
});

test("tipHtml of a slot wait holds its Reason row", () => {
  const nowMs = Date.parse("2026-12-24T14:20:00Z");
  const item = it("OMI-Slot", { status: "in_review", stage: "gate", stage_since: "2026-12-24T14:00:00Z",
    live: { state: "waiting_slot", at: "2026-12-24T14:19:45Z" } });
  const html = tipHtml({ items: [item] }, { dataset: { tip: "OMI-Slot" } }, nowMs);
  assert.match(html, /Gate · waiting for a slot/);
  assert.match(html, /<dt>Reason<\/dt><dd>waits for a free gate slot<\/dd>/);
});
