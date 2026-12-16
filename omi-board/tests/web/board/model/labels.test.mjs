import test from "node:test";
import assert from "node:assert/strict";
import { ICON, STEP_ICON, KIND_TAG, STATUS_LABEL, STATUS_VAR, STAGE_STATUS, STEP_COLOR, DOC_STATUS, DOC_KIND, SEVERITIES, isLeaf } from "../../../../scripts/omi_board/web/board/model/labels.js";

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
