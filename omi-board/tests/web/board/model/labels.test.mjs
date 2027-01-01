import test from "node:test";
import assert from "node:assert/strict";
import { ICON, STEP_ICON, KIND_TAG, STATUS_LABEL, STATUS_VAR, STAGE_STATUS, STEP_COLOR, DOC_STATUS, DOC_KIND, SEVERITIES, isLeaf, shownStatus } from "../../../../scripts/omi_board/web/board/model/labels.js";

test("labels and their constants stay as before", () => {
  assert.equal(KIND_TAG.epic, "Epic");
  assert.equal(KIND_TAG.feature, "FR");
  assert.equal(STATUS_LABEL.todo, "Todo");
  assert.equal(STATUS_VAR.in_progress, "progress");
  assert.equal(STAGE_STATUS.gate, "in_review");
  assert.equal(STEP_COLOR.running, "var(--st-progress)");
  assert.deepEqual(DOC_STATUS, ["draft", "approved", "superseded"]);
  assert.deepEqual(DOC_KIND, ["spec", "plan", "design"]);
  assert.deepEqual(SEVERITIES, ["risk", "nit", "q"]);
  assert.ok(ICON.epic.includes("path"));
  assert.ok(STEP_ICON.done.includes("path"));
  assert.equal(isLeaf({ kind: "task" }), true);
  assert.equal(isLeaf({ kind: "epic" }), false);
  assert.equal(isLeaf({ kind: "bug" }), true);
});

test("the new statuses have their labels and colours", () => {
  assert.equal(STATUS_LABEL.ready, "Ready");
  assert.equal(STATUS_LABEL.waiting, "Waiting");
  assert.equal(STATUS_LABEL.in_qc, "In QC");
  assert.equal(STATUS_VAR.ready, "ready");
  assert.equal(STATUS_VAR.waiting, "dep");
  assert.equal(STATUS_VAR.in_qc, "qc");
});

test("shownStatus tells ready and waiting from waits_for", () => {
  assert.equal(shownStatus({ status: "todo", waits_for: [] }), "ready");
  assert.equal(shownStatus({ status: "todo", waits_for: ["OMI-1"] }), "waiting");
  assert.equal(shownStatus({ status: "in_progress", waits_for: [] }), "in_progress");
  assert.equal(shownStatus({ status: "in_qc" }), "in_qc");
});

test("shownStatus on an older snapshot with none of the new fields", () => {
  assert.doesNotThrow(() => shownStatus({ key: "OMI-1", kind: "task", status: "todo" }));
  assert.equal(shownStatus({ key: "OMI-1", kind: "task", status: "todo" }), "ready");
});

test("isLeaf is a task kind and no group", () => {
  assert.equal(isLeaf({ kind: "task", sub_tasks: [] }), true);
  assert.equal(isLeaf({ kind: "bug", sub_tasks: [] }), true);
  assert.equal(isLeaf({ kind: "chore" }), true);
  assert.equal(isLeaf({ kind: "task", sub_tasks: ["OMI-6"] }), false);
  assert.equal(isLeaf({ kind: "bug", sub_tasks: ["OMI-6"] }), false);
  assert.equal(isLeaf({ kind: "feature" }), false);
});
