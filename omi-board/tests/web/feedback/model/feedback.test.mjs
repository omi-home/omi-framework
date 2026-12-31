import test from "node:test";
import assert from "node:assert/strict";
import { feedbackRows, feedbackCounts, feedbackPlugins } from "../../../../scripts/omi_board/web/feedback/model/feedback.js";


const r = (key, o = {}) => ({
  key, kind: "bug", status: "new", plugin: "omi-board", title: key, blocked: false, seen: 1,
  last_seen: "2026-12-01", ...o,
});

test("feedbackRows filters status", () => {
  const reports = [r("FB-1", { status: "new" }), r("FB-2", { status: "planned" }),
    r("FB-3", { status: "done" }), r("FB-4", { status: "dismissed" })];
  assert.deepEqual(feedbackRows(reports).map((x) => x.key), ["FB-1", "FB-2"]);
  assert.deepEqual(feedbackRows(reports, { status: "new" }).map((x) => x.key), ["FB-1"]);
  assert.deepEqual(feedbackRows(reports, { status: "planned" }).map((x) => x.key), ["FB-2"]);
  assert.deepEqual(feedbackRows(reports, { status: "done" }).map((x) => x.key), ["FB-3"]);
  assert.deepEqual(feedbackRows(reports, { status: "dismissed" }).map((x) => x.key), ["FB-4"]);
});

test("feedbackRows filters plugin, kind and text without case", () => {
  const reports = [r("FB-1", { plugin: "omi-squad", kind: "bug", title: "Gate fails" }),
    r("FB-2", { plugin: "omi-board", kind: "idea", title: "Feedback page" }),
    r("FB-3", { plugin: "", kind: "change", title: "No plugin" })];
  assert.deepEqual(feedbackRows(reports, { plugin: "omi-board" }).map((x) => x.key), ["FB-2"]);
  assert.deepEqual(feedbackRows(reports, { kind: "idea" }).map((x) => x.key), ["FB-2"]);
  assert.deepEqual(feedbackRows(reports, { text: "fb-2" }).map((x) => x.key), ["FB-2"]);
  assert.deepEqual(feedbackRows(reports, { text: "GATE" }).map((x) => x.key), ["FB-1"]);
  assert.deepEqual(feedbackRows(reports, { text: "OMI-SQUAD" }).map((x) => x.key), ["FB-1"]);
  assert.deepEqual(feedbackRows(reports, { text: "missing" }), []);
  assert.deepEqual(feedbackRows(reports, { plugin: "omi-board", kind: "bug" }), []);
});

test("feedbackRows orders by status, blocked, seen, last_seen and number", () => {
  const reports = [
    r("FB-10", { status: "dismissed", blocked: true, seen: 9 }),
    r("FB-9", { status: "done" }),
    r("FB-8", { status: "planned", blocked: true, seen: 1 }),
    r("FB-7", { status: "planned", seen: 3, last_seen: "2026-12-01" }),
    r("FB-6", { status: "planned", seen: 3, last_seen: "2026-12-03" }),
    r("FB-5", { status: "planned", seen: 1, last_seen: "2026-12-05" }),
    r("FB-4", { status: "new", seen: 1, last_seen: "2026-12-01" }),
    r("FB-3", { status: "new", seen: 2, last_seen: "2026-12-01" }),
    r("FB-2", { status: "new", seen: 2, last_seen: "2026-12-02" }),
    r("FB-1", { status: "new", seen: 2, last_seen: "2026-12-02" }),
  ];
  assert.deepEqual(feedbackRows(reports, { status: null }).map((x) => x.key),
    ["FB-2", "FB-1", "FB-3", "FB-4", "FB-8", "FB-6", "FB-7", "FB-5", "FB-9", "FB-10"]);
});

test("feedbackRows breaks equal sort keys by the higher number", () => {
  assert.deepEqual(feedbackRows([r("FB-3"), r("FB-12")]).map((x) => x.key), ["FB-12", "FB-3"]);
});

test("feedbackCounts and feedbackPlugins", () => {
  const reports = [r("FB-1"), r("FB-2", { status: "planned" }), r("FB-3", { status: "done" }),
    r("FB-4", { status: "dismissed" }), r("FB-5", { plugin: "omi-squad" })];
  assert.deepEqual(feedbackCounts(reports), { open: 3, new: 2, planned: 1, done: 1, dismissed: 1 });
  assert.deepEqual(feedbackPlugins(reports), ["omi-board", "omi-squad"]);
  assert.deepEqual(feedbackPlugins([r("FB-1", { plugin: "" }), r("FB-2", { plugin: "z" }),
    r("FB-3", { plugin: "a" })]), ["a", "z"]);
});

test("empty feedback", () => {
  assert.deepEqual(feedbackRows([]), []);
  assert.deepEqual(feedbackCounts([]), { open: 0, new: 0, planned: 0, done: 0, dismissed: 0 });
  assert.deepEqual(feedbackPlugins([]), []);
});
