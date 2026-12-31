import test from "node:test";
import assert from "node:assert/strict";
import { filterOptions, repoOptionsHtml } from "../../../../scripts/omi_board/web/board/components/filter_options.js";

test("filterOptions builds hierarchy and kanban options", () => {
  const snap = { milestones: [{ name: "M1" }, { name: "M2" }] };
  const h = filterOptions("hierarchy", snap);
  assert.deepEqual(h.milestone, ["M1", "M2"]);
  assert.deepEqual(h.kind.map((k) => k[0]), ["epic", "feature", "nfr", "change", "task", "bug", "chore"]);
  assert.deepEqual(h.risk, ["high", "medium", "low"]);
  const k = filterOptions("kanban", snap);
  assert.deepEqual(k.kind.map((x) => x[0]), ["task", "bug", "chore"]);
});

test("repoOptionsHtml lists sorted unique repos with the current one selected", () => {
  const items = [{ repo: "b" }, { repo: "a" }, { repo: "b" }, { repo: null }];
  const html = repoOptionsHtml(items, "a");
  assert.match(html, /<option value="">All repos<\/option>/);
  assert.match(html, /<option selected value="a">a<\/option>/);
  assert.ok(html.indexOf('value="a"') < html.indexOf('value="b"'));
});

test("the hierarchy status filter offers Ready, Waiting and In QC", () => {
  const h = filterOptions("hierarchy", {});
  assert.deepEqual(h.status, [
    ["ready", "Ready"], ["waiting", "Waiting"], ["in_progress", "In progress"],
    ["in_review", "In review"], ["in_qc", "In QC"], ["blocked", "Blocked"],
    ["done", "Done"], ["cancelled", "Cancelled"],
  ]);
});
