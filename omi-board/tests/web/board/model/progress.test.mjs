import test from "node:test";
import assert from "node:assert/strict";
import { progress, why } from "../../../../scripts/omi_board/web/board/model/progress.js";

const it = (key, o = {}) => ({
  key, kind: "task", parent: null, status: "todo", has_plan: false, plan_review: null, waits_for: [], ...o,
});

test("progress counts children and plan review for a plan parent", () => {
  const p = it("P", { kind: "feature", status: "in_progress", has_plan: true });
  const items = [
    p,
    it("A", { parent: "P", status: "done" }),
    it("B", { parent: "P", status: "done" }),
    it("C", { parent: "P", status: "in_progress" }),
    it("D", { parent: "P", status: "blocked" }),
    it("E", { parent: "P", status: "cancelled" }),
    it("N", { parent: "A", status: "done" }),
  ];
  assert.deepEqual(progress(p, items), { done: 2, part: 1, all: 4, review: "", qc: "" });
});

test("progress shows a running plan review", () => {
  const p = it("P", { kind: "feature", status: "in_review", has_plan: true, plan_review: { state: "running", findings: null } });
  const r = progress(p, [p]);
  assert.equal(r.review, "now");
  assert.equal(r.qc, "");
});

test("progress shows a clean plan review", () => {
  const p = it("P", { kind: "feature", status: "in_review", has_plan: true, plan_review: { state: "clean", findings: null } });
  const r = progress(p, [p]);
  assert.equal(r.review, "ok");
  assert.equal(r.qc, "");
});

test("progress shows quality control running", () => {
  const p = it("P", { kind: "feature", status: "in_qc", has_plan: true, plan_review: { state: "clean", findings: null } });
  const r = progress(p, [p]);
  assert.equal(r.review, "ok");
  assert.equal(r.qc, "now");
});

test("progress shows a done parent with a plan", () => {
  const p = it("P", { kind: "feature", status: "done", has_plan: true });
  const r = progress(p, [p]);
  assert.equal(r.review, "ok");
  assert.equal(r.qc, "ok");
});

test("progress has no review or qc without a plan or for an epic", () => {
  const noPlan = it("P", { kind: "feature", status: "in_review", has_plan: false });
  const epic = it("E", { kind: "epic", status: "in_review", has_plan: true });
  assert.deepEqual(progress(noPlan, [noPlan]), { done: 0, part: 0, all: 0, review: null, qc: null });
  assert.deepEqual(progress(epic, [epic]), { done: 0, part: 0, all: 0, review: null, qc: null });
});

test("progress counts children in review and in QC as part", () => {
  const p = it("P", { kind: "feature", status: "in_progress", has_plan: true });
  const items = [
    p,
    it("A", { parent: "P", status: "in_review" }),
    it("B", { parent: "P", status: "in_qc" }),
  ];
  assert.equal(progress(p, items).part, 2);
});

test("progress of a parent with no children has all 0", () => {
  const p = it("P", { kind: "feature", has_plan: true });
  assert.equal(progress(p, [p]).all, 0);
});

test("why explains why an in_review parent waits", () => {
  const p = it("P", { kind: "feature", status: "in_review", has_plan: true });
  const child = it("A", { parent: "P", status: "done" });
  assert.deepEqual(why(p, [p, child]), [["Tasks", "1 of 1 done"], ["Plan review", "to come"], ["QC", "to come"]]);
});

test("why names the open findings of a plan review", () => {
  const p = it("P", { kind: "feature", status: "in_review", has_plan: true, plan_review: { state: "open", findings: 2 } });
  const child = it("A", { parent: "P", status: "done" });
  assert.deepEqual(why(p, [p, child]), [["Tasks", "1 of 1 done"], ["Plan review", "2 open findings"], ["QC", "to come"]]);
});

test("why says a clean parent waits for quality control", () => {
  const p = it("P", { kind: "feature", status: "in_review", has_plan: true, plan_review: { state: "clean", findings: null } });
  const child = it("A", { parent: "P", status: "done" });
  assert.deepEqual(why(p, [p, child]), [["Tasks", "1 of 1 done"], ["Plan review", "finished"], ["QC", "waits for quality control"]]);
});

test("why explains a running review, quality control and a done parent", () => {
  const child = it("A", { parent: "P", status: "done" });
  const running = it("P", { kind: "feature", status: "in_review", has_plan: true, plan_review: { state: "running", findings: null } });
  assert.deepEqual(why(running, [running, child]), [["Tasks", "1 of 1 done"], ["Plan review", "running"], ["QC", "to come"]]);
  const qc = it("P", { kind: "feature", status: "in_qc", has_plan: true });
  assert.deepEqual(why(qc, [qc, child]), [["Tasks", "1 of 1 done"], ["Plan review", "finished"], ["QC", "running"]]);
  const done = it("P", { kind: "feature", status: "done", has_plan: true });
  assert.deepEqual(why(done, [done, child]), [["Tasks", "1 of 1 done"], ["Plan review", "finished"], ["QC", "passed"]]);
});

test("why names only tasks for a parent without a plan or for an epic", () => {
  const epic = it("E", { kind: "epic", status: "done" });
  const epicKids = [1, 2, 3].map((n) => it(`A${n}`, { parent: "E", status: "done" }));
  assert.deepEqual(why(epic, [epic, ...epicKids]), [["Tasks", "3 of 3 done"]]);
  const noPlan = it("P", { kind: "feature", status: "done", has_plan: false });
  const noPlanKids = [it("A", { parent: "P", status: "done" }), it("B", { parent: "P", status: "done" })];
  assert.deepEqual(why(noPlan, [noPlan, ...noPlanKids]), [["Tasks", "2 of 2 done"]]);
  const planned = it("P", { kind: "feature", status: "done", has_plan: true });
  assert.deepEqual(why(planned, [planned, ...noPlanKids]), [
    ["Tasks", "2 of 2 done"], ["Plan review", "finished"], ["QC", "passed"],
  ]);
});

test("why names what a waiting item waits for", () => {
  const dep = it("OMI-1", { status: "in_progress" });
  const t = it("OMI-2", { status: "todo", waits_for: ["OMI-1"] });
  assert.deepEqual(why(t, [dep, t]), [["Waits for", "OMI-1 (In progress)"]]);
});

test("progress of a group with a plan has no review or qc", () => {
  const g = it("OMI-5", { kind: "task", status: "in_review", has_plan: true, sub_tasks: ["OMI-6"] });
  const child = it("OMI-6", { parent: "OMI-5", status: "done" });
  assert.deepEqual(progress(g, [g, child]), { done: 1, part: 0, all: 1, review: null, qc: null });
});

test("why counts the children of an in_progress parent, blocked first", () => {
  const p = it("P", { kind: "feature", status: "in_progress" });
  const items = [
    p,
    it("A", { parent: "P", status: "done" }),
    it("B", { parent: "P", status: "done" }),
    it("C", { parent: "P", status: "in_progress" }),
    it("D", { parent: "P", status: "todo", waits_for: ["Z"] }),
    it("E", { parent: "P", status: "blocked" }),
    it("F", { parent: "P", status: "cancelled" }),
  ];
  assert.deepEqual(why(p, items), [
    ["Blocked", "1"], ["In progress", "1"], ["Waiting", "1"], ["Done", "2"],
  ]);
});
