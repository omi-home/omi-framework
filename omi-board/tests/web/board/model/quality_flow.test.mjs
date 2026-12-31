import test from "node:test";
import assert from "node:assert/strict";
import { isQuality, qualitySteps } from "../../../../scripts/omi_board/web/board/model/quality_flow.js";
import { flowSteps } from "../../../../scripts/omi_board/web/board/model/board.js";

const NOW = Date.parse("2026-12-30T15:00:00Z");
const SINCE = "2026-12-30T14:40:00Z";
const AGENT = {
  slot: "senior-qc-1", profile: "senior-qc-1", model: "claude-opus-5-5", effort: "high",
  harness: "claudecode", account: "acc", outcome: "running", at: "2026-12-30T14:56:00Z",
};
const LIVE = { state: "working", at: "2026-12-30T14:59:45Z", done: 14, total: 36 };
const STALE = { state: "working", at: "2026-12-30T14:58:00Z", done: 14, total: 36 };

const it = (key, o = {}) => ({
  key, kind: "task", parent: null, status: "todo", stage: null, assignee: null, stage_since: null,
  milestone: "M1", repo: "r", title: key, labels: [], trail: {}, reworks: {}, agents: {}, ...o,
});
const qc = (o = {}) => it("OMI-327", {
  kind: "chore", status: "in_progress", stage: "running", stage_since: SINCE,
  labels: ["quality-control"], ...o,
});

test("isQuality is a chore with the quality-control label", () => {
  assert.equal(isQuality(qc()), true);
  assert.equal(isQuality(qc({ labels: [] })), false);
  assert.equal(isQuality(qc({ kind: "task" })), false);
  assert.equal(isQuality(it("OMI-699", { labels: ["quality-control"] })), false);
  assert.equal(isQuality(it("OMI-699", { status: "in_progress", stage: "running" })), false);
});

test("Prepare is now when no quality run began since stage_since", () => {
  const s = flowSteps(qc(), NOW);
  assert.deepEqual(s, qualitySteps(qc(), NOW));
  assert.deepEqual(s.map((x) => [x.id, x.label, x.state]), [
    ["prepare", "Prepare", "now"], ["check", "Check", "todo"], ["result", "Result", "todo"],
  ]);
  assert.equal(s[1].count, null);
  assert.equal(s[0].agent, "");
});

test("Check is now with the agent and count when the run began", () => {
  const s = flowSteps(qc({ agents: { quality: AGENT }, live: LIVE }), NOW);
  assert.deepEqual(s.map((x) => [x.id, x.state]), [["prepare", "done"], ["check", "now"], ["result", "todo"]]);
  assert.equal(s[1].agent, "senior-qc-1");
  assert.equal(s[1].model, "Opus 5.5 · high");
  assert.equal(s[1].harness, "claudecode");
  assert.deepEqual(s[1].count, { done: 14, total: 36 });
});

test("Check has no count when the sign carries none", () => {
  const s = qualitySteps(qc({ agents: { quality: AGENT }, live: { state: "working", at: LIVE.at } }), NOW);
  assert.equal(s[1].state, "now");
  assert.equal(s[1].count, null);
});

test("a stale sign stops Check and keeps its count", () => {
  const s = qualitySteps(qc({ agents: { quality: AGENT }, live: STALE }), NOW);
  assert.deepEqual(s.map((x) => [x.id, x.state]), [["prepare", "done"], ["check", "stopped"], ["result", "todo"]]);
  assert.deepEqual(s[1].count, { done: 14, total: 36 });
});

test("an older squad at stage review sits at Check without a count", () => {
  const s = qualitySteps(qc({ status: "in_review", stage: "review", agents: {}, live: null }), NOW);
  assert.deepEqual(s.map((x) => [x.id, x.state]), [["prepare", "done"], ["check", "now"], ["result", "todo"]]);
  assert.equal(s[1].agent, "");
  assert.equal(s[1].count, null);
});

test("a quality run from the week before does not start Check on a new stage", () => {
  const s = qualitySteps(qc({ agents: { quality: { ...AGENT, at: "2026-12-23T10:00:00Z" } } }), NOW);
  assert.deepEqual(s.map((x) => [x.id, x.state]), [["prepare", "now"], ["check", "todo"], ["result", "todo"]]);
});

test("a zero total gives no count", () => {
  const s = qualitySteps(qc({ agents: { quality: AGENT }, live: { ...LIVE, done: 0, total: 0 } }), NOW);
  assert.equal(s[1].state, "now");
  assert.equal(s[1].count, null);
});

test("a done quality chore has all three steps done", () => {
  const s = qualitySteps(qc({ status: "done", stage: "done", agents: { quality: AGENT }, live: LIVE }), NOW);
  assert.deepEqual(s.map((x) => x.state), ["done", "done", "done"]);
});

test("a blocked quality chore fails at its current step", () => {
  const atCheck = qualitySteps(qc({ status: "blocked", agents: { quality: AGENT }, live: LIVE }), NOW);
  assert.deepEqual(atCheck.map((x) => x.state), ["done", "fail", "todo"]);
  const atPrepare = qualitySteps(qc({ status: "blocked" }), NOW);
  assert.deepEqual(atPrepare.map((x) => x.state), ["fail", "todo", "todo"]);
});

test("a quality chore never waits for a slot", () => {
  const s = qualitySteps(qc({ agents: { quality: AGENT }, live: { state: "waiting_slot", at: LIVE.at } }), NOW);
  assert.equal(s[1].state, "now");
});

test("a normal task keeps its own steps", () => {
  const s = flowSteps(it("OMI-699", { status: "in_progress", stage: "running" }), NOW);
  assert.deepEqual(s.map((x) => x.id), ["ready", "running", "gate", "review", "merging", "done"]);
});
