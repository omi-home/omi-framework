import test from "node:test";
import assert from "node:assert/strict";
import {
  columns, filterItems, agentRows, diffSnapshots, elapsed, money, runCost, flowSteps, reworkSummary, modelLabel, containerDone, findingRows, findingCounts, isClosed, isWaiting, waitingLabel, exactKey, stripChips, railTab, stepDetail, stepTip, harnessChip, pipelineItems, isGroup,
  STALE_MS, isStopped, waitsForSlot, stoppedKeys, onlySignsChanged,
} from "../../../../scripts/omi_board/web/board/model/board.js";
import { pill } from "../../../../scripts/omi_board/web/board/components/fragments.js";


const SRC_FILES = ["main.js", "board/components/chrome.js", "board/components/strip.js", "board/components/hierarchy.js", "board/components/kanban.js", "board/components/documents.js", "board/components/findings.js", "board/components/panel.js", "board/components/tooltip.js", "filters/components/filter_bar.js", "board/model/labels.js"];
async function boardSources() {
  const { readFile } = await import("node:fs/promises");
  const parts = await Promise.all(SRC_FILES.map((f) => readFile(new URL(`../../../../scripts/omi_board/web/${f}`, import.meta.url), "utf8")));
  return parts.join("\n");
}

const it = (key, o = {}) => ({
  key, kind: "task", parent: null, status: "todo", stage: null, assignee: null, stage_since: null,
  milestone: "M1", repo: "r", title: key, trail: {}, reworks: {}, agents: { engineer: null, review: null }, ...o,
});

test("opencode has its own harness chip", () => {
  assert.deepEqual(harnessChip("opencode"), { mono: "OC", color: "#6366f1" });
});

test("harnessChip", () => {
  assert.deepEqual(harnessChip("claudecode"), { mono: "CC", color: "#d97757" });
  assert.deepEqual(harnessChip("dsh"), { mono: "DS", color: "var(--text-muted)" });
});

test("stepDetail", () => {
  const s = { state: "now", model: "Opus 5.5 · high", harness: "claudecode", account: "minibox.ttin" };
  assert.deepEqual(stepDetail(s), { model: "Opus 5.5 · high", harness: "claudecode", account: "minibox.ttin" });
  assert.deepEqual(stepDetail({ ...s, state: "done" }), { model: "", harness: "", account: "" });
  assert.deepEqual(stepDetail({ state: "fail", model: "script", harness: "", account: "" }), { model: "", harness: "", account: "" });
  assert.deepEqual(stepDetail({ ...s, account: null }), { model: "Opus 5.5 · high", harness: "claudecode", account: "" });
});

test("columns sorts tasks by shownStatus into ready, waiting and the rest", () => {
  const c = columns([it("F", { kind: "feature" }), it("A", { status: "blocked" }), it("B", { status: "done" }),
    it("C"), it("D", { status: "todo", waits_for: ["OMI-1"] }), it("E", { status: "in_progress" }),
    it("G", { status: "in_review" }), it("H", { status: "in_qc" })]);
  assert.deepEqual(Object.keys(c), ["ready", "waiting", "in_progress", "in_review", "blocked"]);
  assert.deepEqual(c.ready.map((x) => x.key), ["C"]);
  assert.deepEqual(c.waiting.map((x) => x.key), ["D"]);
  assert.deepEqual(c.in_progress.map((x) => x.key), ["E"]);
  assert.deepEqual(c.in_review.map((x) => x.key), ["G"]);
  assert.deepEqual(c.blocked.map((x) => x.key), ["A"]);
  assert.equal(Object.values(c).flat().some((x) => ["F", "B", "H"].includes(x.key)), false);
});

test("filterItems", () => {
  const items = [it("OMI-1", { kind: "feature" }), it("OMI-3", { parent: "OMI-1" }), it("OMI-4", { parent: "OMI-1", milestone: "M2" }),
    it("OMI-9", { milestone: "M2" })];
  assert.deepEqual(filterItems(items, { text: "omi-3" }).map((x) => x.key), ["OMI-1", "OMI-3"]);
  const deep = [it("E", { kind: "epic" }), it("F", { kind: "nfr", parent: "E" }), it("T", { parent: "F" }), it("X")];
  assert.deepEqual(filterItems(deep, { text: "t" }).map((x) => x.key), ["E", "F", "T"]);
});

test("filterItems with a view filter", () => {
  const items = [it("F", { kind: "feature" }), it("A", { parent: "F", risk: "high", priority: "p0" }),
    it("B", { parent: "F", risk: "low", status: "done" }), it("C", { milestone: "M2", risk: "high" })];
  const f = (o) => ({ milestone: [], kind: [], status: [], priority: [], risk: [], hideDone: false, ...o });
  assert.deepEqual(filterItems(items, { filter: f({ risk: ["high"] }) }).map((x) => x.key), ["F", "A", "C"]);
  assert.deepEqual(filterItems(items, { filter: f({ milestone: ["M1"], hideDone: true }) }).map((x) => x.key), ["F", "A"]);
  assert.deepEqual(filterItems(items, { filter: f({ milestone: ["gone"] }) }), []);
  assert.equal(filterItems(items, { repo: "", text: "", filter: null }).length, 4);
});

test("a status filter compares shownStatus", () => {
  const items = [it("W", { status: "todo", waits_for: ["OMI-9"] }), it("R", { status: "todo" }),
    it("P", { status: "in_progress" }), it("Q", { status: "in_qc" })];
  const f = (o) => ({ milestone: [], kind: [], status: [], priority: [], risk: [], hideDone: false, ...o });
  assert.deepEqual(filterItems(items, { filter: f({ status: ["waiting"] }) }).map((x) => x.key), ["W"]);
  assert.deepEqual(filterItems(items, { filter: f({ status: ["ready"] }) }).map((x) => x.key), ["R"]);
  assert.deepEqual(filterItems(items, { filter: f({ status: ["in_qc"] }) }).map((x) => x.key), ["Q"]);
});

test("agentRows", () => {
  const items = [
    it("A", { status: "in_review", stage: "review", agents: { engineer: null, review: { slot: "reviewer", model: "opus", effort: "high", outcome: "running" } } }),
    it("B", { stage: "ready" }), it("C", { status: "blocked", stage: "gate" }),
  ];
  assert.deepEqual(agentRows(items), [{ agent: "reviewer", key: "A", stage: "review", model: "Opus · high" }]);
});

test("diffSnapshots", () => {
  const prev = { items: [it("A"), it("B")] };
  const next = { items: [it("A", { status: "done" }), it("B", { title: "x" }), it("C")] };
  assert.deepEqual(diffSnapshots(prev, next), { added: ["C"], moved: ["A"], changed: ["B"] });
  assert.deepEqual(diffSnapshots(null, next), { added: [], moved: [], changed: [] });
});

test("runCost shows unpriced only for a finished run with no price", () => {
  assert.equal(runCost({ cost_usd: null, outcome: "ok" }), "unpriced");
  assert.equal(runCost({ cost_usd: null, outcome: "running" }), "$0.00");
  assert.equal(runCost({ cost_usd: 1.17, outcome: "ok" }), "$1.17");
});

test("elapsed and money", () => {
  assert.equal(elapsed("2026-12-05T10:00:00.000Z", Date.parse("2026-12-05T11:03:10Z")), "1h 3m");
  assert.equal(elapsed("2026-12-05T10:00:00.000Z", Date.parse("2026-12-05T10:00:45Z")), "45s");
  assert.equal(elapsed("2026-12-05T10:00:00.000Z", Date.parse("2026-12-05T10:04:10Z")), "4m");
  assert.equal(elapsed(null, 0), "");
  assert.equal(money(1.17), "$1.17");
  assert.equal(money(0), "$0.00");
  assert.equal(money(0.31), "$0.31");
});

test("flowSteps in review", () => {
  const item = it("A", {
    status: "in_review", stage: "review", reworks: { gate: 1 },
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z", review: "2026-12-05T10:12:00Z" },
    agents: {
      engineer: { slot: "engineer", model: "sonnet", effort: "medium", outcome: "ok" },
      review: { slot: "reviewer", model: "opus", effort: "high", outcome: "running", harness: "claudecode", account: "minibox.ttin" },
    },
  });
  const s = flowSteps(item, Date.parse("2026-12-05T10:20:00Z"));
  assert.deepEqual(s.map((x) => x.state), ["done", "done", "done", "now", "todo", "todo"]);
  assert.equal(s[3].agent, "reviewer");
  assert.equal(s[3].model, "Opus · high");
  assert.equal(s[3].harness, "claudecode");
  assert.equal(s[3].account, "minibox.ttin");
  assert.equal(s[2].harness, "");
  assert.equal(s[2].model, "script");
  assert.equal(s[2].sentBack, 1);
  assert.equal(s[1].duration, "10m");
  assert.equal(s[1].agent, "engineer");
  assert.equal(s[3].interrupted, undefined);
});

test("flowSteps blocked and interrupted", () => {
  const b = flowSteps(it("A", { status: "blocked", stage: null }), 0);
  assert.equal(b[1].state, "fail");
  const i = flowSteps(it("B", { stage: "ready", agents: { engineer: { slot: "engineer", model: "sonnet", effort: "low", outcome: "running" }, review: null } }), 0);
  assert.equal(i[1].interrupted, true);
});

test("flowSteps waiting item fails at the step it stopped", () => {
  const w = flowSteps(it("A", { status: "blocked", stage: "waiting", stage_before: "gate" }), 0);
  assert.equal(w[2].state, "fail");
  assert.equal(w[1].state, "done");
});

test("reworkSummary", () => {
  const r = reworkSummary(it("A", { reworks: { review: 1, gate: 1 } }));
  assert.equal(r.total, 2);
  assert.equal(r.farthest, 3);
  assert.deepEqual(r.parts.map((p) => p.stage), ["gate", "review"]);
  assert.equal(reworkSummary(it("B")).farthest, null);
});

test("modelLabel", () => {
  assert.equal(modelLabel("claude-opus-5-5"), "Opus 5.5");
  assert.equal(modelLabel("claude-haiku-5-5-20261001"), "Haiku 5.5");
  assert.equal(modelLabel("claude-opus-5-5[1m]"), "Opus 5.5");
  assert.equal(modelLabel("claude-haiku-5-5-20261001[1m]"), "Haiku 5.5");
  assert.equal(modelLabel("opus"), "Opus");
  assert.equal(modelLabel("gpt-4o"), "gpt-4o");
});

test("containerDone is status === done", () => {
  const f = it("F", { kind: "feature" });
  const t = (k, status, o = {}) => it(k, { parent: "F", status, ...o });
  assert.equal(containerDone({ ...f, status: "done" }, [{ ...f, status: "done" }]), true);
  assert.equal(containerDone(f, [f, t("A", "done"), t("B", "done")]), false);
  assert.equal(containerDone({ ...f, status: "in_review" }, [f, t("A", "done"), t("B", "done")]), false);
  assert.equal(containerDone({ ...f, status: "cancelled" }, [f]), false);
});

test("Hide done keeps a parent in review even when every child is done", () => {
  const items = [it("F", { kind: "feature", status: "in_review" }), it("A", { parent: "F", status: "done" }),
    it("G", { kind: "feature", status: "done" }), it("B", { parent: "G", status: "done" })];
  const keys = filterItems(items, { filter: { hideDone: true } }).map((x) => x.key);
  assert.deepEqual(keys, ["F"]);
});

test("filterItems hideDone hides cancelled leaves too", () => {
  const items = [it("F", { kind: "feature" }), it("A", { parent: "F", status: "done" }),
    it("B", { parent: "F", status: "cancelled" }), it("C", { parent: "F", status: "todo" })];
  const f = { milestone: [], kind: [], status: [], priority: [], risk: [], hideDone: true };
  assert.deepEqual(filterItems(items, { filter: f }).map((x) => x.key), ["F", "C"]);
  const allClosed = [it("F", { kind: "feature", status: "done" }), it("A", { parent: "F", status: "done" }),
    it("B", { parent: "F", status: "cancelled" })];
  assert.deepEqual(filterItems(allClosed, { filter: f }).map((x) => x.key), []);
});

const fd = (key, o = {}) => ({ key, status: "open", severity: "nit", repo: "r", file: "a.py", line_start: 1, line_end: null,
  text: key, found_in: null, fixed_by: null, created_at: "2026-01-01T00:00:00Z", ...o });

test("findingRows orders risk, nit, q, unknown last; oldest first; filters", () => {
  const all = [fd("F-1", { severity: "q" }), fd("F-2", { severity: "nit", created_at: "2026-01-03T00:00:00Z" }),
    fd("F-3", { severity: "risk", repo: "s" }), fd("F-4", { severity: "nit" }), fd("F-5", { severity: "zzz" }),
    fd("F-6", { severity: "bug" })];
  assert.deepEqual(findingRows(all).map((f) => f.key), ["F-3", "F-4", "F-2", "F-1", "F-5", "F-6"]);
  assert.deepEqual(findingRows(all, { repo: "r" }).map((f) => f.key).slice(0, 2), ["F-4", "F-2"]);
  assert.deepEqual(findingRows(all, { severity: "risk" }).map((f) => f.key), ["F-3"]);
});

test("findingCounts", () => {
  assert.deepEqual(findingCounts([fd("A"), fd("B", { status: "planned" }), fd("C")]), { open: 2, planned: 1 });
  assert.deepEqual(findingCounts([]), { open: 0, planned: 0 });
});

test("isClosed for done and cancelled, not for open statuses", () => {
  assert.equal(isClosed(it("A", { status: "done" })), true);
  assert.equal(isClosed(it("B", { status: "cancelled" })), true);
  assert.equal(isClosed(it("C", { status: "todo" })), false);
  assert.equal(isClosed(it("D", { status: "blocked" })), false);
  assert.equal(isClosed(it("E", { status: "in_progress", stage: "running" })), false);
});

test("isWaiting and the waiting pill", () => {
  assert.equal(isWaiting(it("A", { stage: "waiting", status: "in_review" })), true);
  assert.equal(isWaiting(it("B", { stage: "merging" })), false);
  assert.equal(isWaiting(it("C")), false);
  const now = Date.parse("2026-12-07T10:30:00Z");
  assert.equal(waitingLabel(it("A", { stage: "waiting", stage_since: "2026-12-07T10:00:00Z" }), now), "needs main · 30m");
  assert.equal(waitingLabel(it("A", { stage: "waiting" }), now), "needs main");
  assert.equal(agentRows([it("A", { stage: "waiting", status: "in_review" })]).length, 0);
});

test("exactKey", () => {
  const items = [it("OMI-68"), it("OMI-7")];
  assert.equal(exactKey(items, " omi-68 "), "OMI-68");
  assert.equal(exactKey(items, "OMI-6"), null);
  assert.equal(exactKey(items, ""), null);
});

test("stripChips: one chip per row, in row order; one idle chip when empty", () => {
  const rows = [
    { agent: "engineer", key: "OMI-1", stage: "running", model: "Sonnet 5.5 · medium" },
    { agent: "gate", key: "OMI-3", stage: "gate", model: "script" },
    { agent: "engineer", key: "OMI-2", stage: "running", model: "Sonnet 5.5 · medium" },
  ];
  const chips = stripChips(rows);
  assert.equal(chips.length, 3);
  assert.deepEqual(chips.map((c) => c.row?.key), ["OMI-1", "OMI-3", "OMI-2"]);
  assert.deepEqual(chips.map((c) => c.agent), ["engineer", "gate", "engineer"]);
  assert.equal(chips.some((c) => c.agent === "eng-1" || c.agent === "rev-1"), false);
  assert.deepEqual(stripChips([]), [{ agent: null, row: null }]);
});

test("filterItems hideDone hides a container whose leaves are all done", () => {
  const items = [it("E", { kind: "epic" }), it("F1", { kind: "feature", parent: "E", status: "done" }), it("A", { parent: "F1", status: "done" }), it("B", { parent: "F1", status: "done" }),
    it("F2", { kind: "feature", parent: "E" }), it("C", { parent: "F2", status: "done" }), it("D", { parent: "F2" })];
  const keys = filterItems(items, { filter: { hideDone: true } }).map((x) => x.key);
  assert.deepEqual(keys, ["E", "F2", "D"]);
  assert.equal(containerDone(items[4], items), false);
});

test("railTab", () => {
  assert.equal(railTab(null), "quota");
  assert.equal(railTab("activity"), "activity");
  assert.equal(railTab("history"), "history");
  assert.equal(railTab("nope"), "quota");
});

test("the rail has three tabs and no halves", async () => {
  const { readFile } = await import("node:fs/promises");
  const js = await boardSources();
  for (const id of ["rt-quota", "rt-activity", "rt-history"]) assert.match(js, new RegExp(`id="${id}"`));
  assert.doesNotMatch(js, /class="half"/);
});

test("History tab paints through the quota request sequence", async () => {
  const { readFile } = await import("node:fs/promises");
  const js = await boardSources();
  const tab = js.slice(js.indexOf("function setRailTab"), js.indexOf("// Filter bar state"));
  assert.ok(js.includes('showQuota($("#quota"), (data)'));
  assert.ok(tab.includes("refreshRail()"));
  assert.ok(tab.includes("histShown()"));
  assert.ok(tab.includes("historyList"));
  assert.doesNotMatch(js, /histSeq|paintRailHist/);
});

test("stepTip: engineer running", () => {
  const item = it("OMI-9", { title: "Fix it", status: "in_progress", stage: "running", stage_since: "2026-12-10T10:00:00Z",
    agents: { engineer: { slot: "e1", profile: "middle-engineer-1", model: "claude-sonnet-5-5", effort: "medium", harness: "claudecode", account: "sub-2", outcome: "running" }, review: null } });
  const now = Date.parse("2026-12-10T10:04:12Z");
  const step = flowSteps(item, now).find((s) => s.state === "now");
  const t = stepTip(item, step, now);
  assert.equal(t.heading, "OMI-9 · Engineer");
  assert.equal(t.title, "Fix it");
  assert.deepEqual(t.rows.map((r) => r[0]), ["Agent", "Profile", "Model", "Harness", "Account", "Elapsed"]);
  assert.deepEqual(t.rows[1], ["Profile", "middle-engineer-1"]);
  assert.deepEqual(t.rows[2], ["Model", "Sonnet 5.5 · medium"]);
  assert.equal(t.rework, "");
});

test("stepTip: gate is a script", () => {
  const item = it("A", { status: "in_progress", stage: "gate", reworks: { review: 1 } });
  const step = flowSteps(item, 0).find((s) => s.id === "gate");
  const t = stepTip(item, step, 0);
  assert.deepEqual(t.rows[0], ["Agent", "script (no model)"]);
  assert.equal(t.rows.some((r) => r[0] === "Model"), false);
  assert.equal(t.rework, "1× review findings");
});

test("stepTip: waiting item shows blocked heading and reason", () => {
  const item = it("B", { status: "blocked", stage: "waiting", stage_before: "gate" });
  const step = flowSteps(item, 0).find((s) => s.state === "fail");
  const t = stepTip(item, step, 0);
  assert.match(t.heading, / · blocked$/);
  assert.deepEqual(t.rows.at(-1), ["Reason", "needs main"]);
});

test("flowSteps: a waiting item that is not blocked waits, it does not run", () => {
  const item = it("W", { status: "in_review", stage: "waiting", stage_before: "review", stage_since: "2026-12-10T10:00:00Z" });
  const now = Date.parse("2026-12-10T10:12:00Z");
  const step = flowSteps(item, now).find((s) => s.id === "review");
  assert.equal(step.state, "wait");
  const t = stepTip(item, step, now);
  assert.match(t.heading, / · waiting$/);
  assert.deepEqual(t.rows.filter((r) => r[0] === "Elapsed" || r[0] === "Reason"), [["Elapsed", "12m"], ["Reason", "needs main"]]);
});

test("a low risk item skips the review step before, at and after Merge and at Done", () => {
  const base = { risk: "low", trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z" } };
  // Catches: a low risk task showing Review as done or todo instead of skipped.
  const atGate = flowSteps(it("A", { ...base, status: "in_review", stage: "gate" }), 0);
  assert.equal(atGate[3].state, "skipped");
  const atMerge = flowSteps(it("A", { ...base, status: "in_review", stage: "merging", trail: { ...base.trail, merging: "2026-12-05T10:20:00Z" } }), 0);
  assert.equal(atMerge[3].state, "skipped");
  assert.equal(atMerge[4].state, "now");
  assert.equal(atMerge[2].state, "done");
  const atDone = flowSteps(it("A", { ...base, status: "done", stage: "done", trail: { ...base.trail, merging: "2026-12-05T10:20:00Z", done: "2026-12-05T10:30:00Z" } }), 0);
  assert.equal(atDone[3].state, "skipped");
  assert.equal(atDone[4].state, "done");
  assert.equal(atDone[5].state, "now");
});

test("a low risk item with a review in its trail shows its review", () => {
  // Catches: a reviewed low risk (or re-risked) task having its review hidden as skipped.
  const s = flowSteps(it("A", { risk: "low", status: "in_review", stage: "merging",
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z", review: "2026-12-05T10:12:00Z", merging: "2026-12-05T10:20:00Z" } }), 0);
  assert.equal(s[3].state, "done");
  const atReview = flowSteps(it("A", { risk: "low", status: "in_review", stage: "review", trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z" } }), 0);
  assert.equal(atReview[3].state, "now");
});

test("a rechecking item sits at Merge", () => {
  // Catches: review -> merging -> gate showing Gate as current instead of Merge.
  const item = it("A", { status: "in_review", stage: "gate", rechecking: true, risk: "medium",
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z", review: "2026-12-05T10:12:00Z", merging: "2026-12-05T10:20:00Z" },
    stage_since: "2026-12-05T10:21:00Z" });
  const s = flowSteps(item, Date.parse("2026-12-05T10:26:00Z"));
  assert.deepEqual(s.map((x) => x.state), ["done", "done", "done", "done", "now", "todo"]);
  assert.equal(s[4].label, "Merge · re-check");
  const t = stepTip(item, s[4], Date.parse("2026-12-05T10:26:00Z"));
  assert.equal(t.heading, "A · Merge · re-check");
  assert.deepEqual(t.rows.find((r) => r[0] === "Reason"), ["Reason", "develop moved: the gate runs again on the rebased branch"]);
  assert.deepEqual(agentRows([item]), [{ agent: "gate", key: "A", stage: "gate", model: "script" }]);
});

test("a rechecking item parked at waiting shows Merge waiting", () => {
  // Catches: a waiting re-check item sitting at Gate instead of Merge.
  const item = it("A", { status: "blocked", stage: "waiting", stage_before: "gate", rechecking: true, risk: "medium",
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z", review: "2026-12-05T10:12:00Z", merging: "2026-12-05T10:20:00Z" } });
  const s = flowSteps(item, 0);
  const merge = s.find((x) => x.id === "merging");
  assert.equal(item.rechecking, true);
  assert.equal(merge.state, "fail");
  assert.equal(merge.label, "Merge · re-check");
  const t = stepTip(item, merge, 0);
  assert.deepEqual(t.rows.find((r) => r[0] === "Reason"), ["Reason", "develop moved: the gate runs again on the rebased branch"]);
});

test("durations skip a skipped step", () => {
  // Catches: the gate duration ending at a skipped review (no time) or vanishing.
  const item = it("A", { risk: "low", status: "in_review", stage: "merging",
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z", merging: "2026-12-05T10:20:00Z" } });
  const s = flowSteps(item, 0);
  assert.equal(s[2].duration, "9m");
  assert.equal(s[3].state, "skipped");
  const done = flowSteps(it("A", { ...item, status: "done", stage: "done",
    trail: { ...item.trail, done: "2026-12-05T10:30:00Z" } }), 0);
  assert.equal(done[4].duration, "10m");
});

test("reworkSummary: merging reads merge conflict or failed re-check", () => {
  // Catches: a failed re-check counting as a plain merge conflict.
  const t = stepTip(it("M", { reworks: { merging: 1 } }), flowSteps(it("M", { reworks: { merging: 1 } }), 0)[4], 0);
  assert.equal(t.rework, "1× merge conflict or failed re-check");
});

test("a queued item from review sits at Merge in queue with no agent row", () => {
  // Catches: a queued item still showing Review as current and an agent row.
  const item = it("A", { status: "in_review", stage: "review", queued: true, risk: "low",
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z", review: "2026-12-05T10:12:00Z" },
    agents: { engineer: null, review: { slot: "reviewer", model: "opus", effort: "high", outcome: "pass" } },
    stage_since: "2026-12-05T10:15:00Z" });
  const s = flowSteps(item, Date.parse("2026-12-05T10:20:00Z"));
  assert.deepEqual(s.map((x) => x.state), ["done", "done", "done", "done", "wait", "todo"]);
  assert.equal(s[4].label, "Merge · in queue");
  const t = stepTip(item, s[4], Date.parse("2026-12-05T10:20:00Z"));
  assert.equal(t.heading, "A · Merge · in queue · waiting");
  assert.deepEqual(t.rows.find((r) => r[0] === "Reason"), ["Reason", "waits for its turn to merge"]);
  assert.equal(agentRows([item]).length, 0);
});

test("a queued low risk item from gate sits at Merge in queue", () => {
  // Catches: a queued low risk item still at Gate while its review is skipped.
  const item = it("A", { status: "in_review", stage: "gate", queued: true, risk: "low",
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z" },
    stage_since: "2026-12-05T10:15:00Z" });
  const s = flowSteps(item, Date.parse("2026-12-05T10:20:00Z"));
  assert.equal(s[3].state, "skipped");
  assert.equal(s[4].state, "wait");
  assert.equal(s[4].label, "Merge · in queue");
  const t = stepTip(item, s[4], Date.parse("2026-12-05T10:20:00Z"));
  assert.deepEqual(t.rows.find((r) => r[0] === "Reason"), ["Reason", "waits for its turn to merge"]);
  assert.equal(agentRows([item]).length, 0);
});

test("a queued item from waiting sits at Merge in queue", () => {
  // Catches: a queued waiting item keeping the waiting-for-main reason and a gate agent row.
  const item = it("A", { status: "blocked", stage: "waiting", stage_before: "review", queued: true, risk: "medium",
    trail: { ready: "2026-12-05T10:00:00Z", running: "2026-12-05T10:01:00Z", gate: "2026-12-05T10:11:00Z", review: "2026-12-05T10:12:00Z" },
    stage_since: "2026-12-05T10:15:00Z" });
  const s = flowSteps(item, Date.parse("2026-12-05T10:20:00Z"));
  assert.equal(s[4].state, "wait");
  assert.equal(s[4].label, "Merge · in queue");
  const t = stepTip(item, s[4], Date.parse("2026-12-05T10:20:00Z"));
  assert.deepEqual(t.rows.find((r) => r[0] === "Reason"), ["Reason", "waits for its turn to merge"]);
  assert.equal(agentRows([item]).length, 0);
});

test("the squad footer does not reuse the Settings .squad class", async () => {
  const { readFile } = await import("node:fs/promises");
  const js = await boardSources();
  const css = await readFile(new URL("../../../../scripts/omi_board/web/app.css", import.meta.url), "utf8");
  assert.match(js, /<section class="squadbar" id="strip"/);
  assert.equal((css.match(/^\.squad \{/gm) || []).length, 1);   // only Settings' grid rule
  assert.doesNotMatch(js, /class="waiting"/);   // a waiting task is only its pipe row
});

test("the footer toggle does not re-render and the closed body is inert", async () => {
  const { readFile } = await import("node:fs/promises");
  const js = await boardSources();
  const body = js.slice(js.indexOf("function toggleSquad"), js.indexOf("\n}\n", js.indexOf("function toggleSquad")));
  assert.doesNotMatch(body, /renderStrip\(|render\(/);
  assert.match(body, /inert/);
});

test("renderStrip clears a stale hidden state when another tab opened the footer", async () => {
  const { readFile } = await import("node:fs/promises");
  const js = await boardSources();
  assert.match(js, /if \(first \|\| !closed\) bodyEl\.hidden = closed;/);
});

test("the Settings tab bar is pinned to the top of the content area", async () => {
  const { readFile } = await import("node:fs/promises");
  const css = await readFile(new URL("../../../../scripts/omi_board/web/app.css", import.meta.url), "utf8");
  assert.match(css, /\.set-wrap \.tabs\s*\{[^}]*position:\s*sticky/);
});

const LIVE_NOW = Date.parse("2026-12-24T14:20:00Z");
const liveItem = (stage, o = {}) => it(`L-${stage}`, {
  status: "in_progress", stage, stage_since: "2026-12-24T14:00:00Z",
  agents: { engineer: { slot: "eng-1", profile: "p1", model: "claude-sonnet-5-5", effort: "medium", harness: "claudecode", account: "acc", outcome: "running" }, review: { slot: "rev-1", profile: "p2", model: "claude-opus-5-5", effort: "high", harness: "claudecode", account: "acc", outcome: "running" } },
  live: { state: "working", at: "2026-12-24T14:19:00Z" }, ...o,
});

test("the stale boundary is 90s: a sign of 90s is alive, 91s is stopped", () => {
  // Catches: a task still shown running past the stale window.
  assert.equal(STALE_MS, 90000);
  const at = (ageS) => liveItem("running", { live: { state: "working", at: new Date(LIVE_NOW - ageS * 1000).toISOString() } });
  assert.equal(isStopped(at(90), LIVE_NOW), false);
  assert.equal(isStopped(at(91), LIVE_NOW), true);
  assert.equal(isStopped(at(89), LIVE_NOW), false);
});

test("isStopped and waitsForSlot need a fresh active, unblocked sign only in the matching state", () => {
  // Catches: tasks with no sign, blocked tasks and trailing stages painted stopped.
  const old = "2026-12-24T13:00:00Z";
  const variants = [
    liveItem("running", { live: null }),
    liveItem("running", { status: "blocked", live: { state: "working", at: old } }),
    liveItem("waiting", { live: { state: "working", at: old } }),
    liveItem("ready", { live: { state: "working", at: old } }),
    liveItem("done", { status: "done", live: { state: "working", at: old } }),
  ];
  for (const x of variants) {
    assert.equal(isStopped(x, LIVE_NOW), false, x.key);
    assert.equal(waitsForSlot(x, LIVE_NOW), false, x.key);
  }
  const slot = liveItem("gate", { live: { state: "waiting_slot", at: "2026-12-24T14:19:30Z" } });
  assert.equal(waitsForSlot(slot, LIVE_NOW), true);
  assert.equal(isStopped(slot, LIVE_NOW), false);
  const slotOld = liveItem("gate", { live: { state: "waiting_slot", at: old } });
  assert.equal(waitsForSlot(slotOld, LIVE_NOW), false);
  assert.equal(isStopped(slotOld, LIVE_NOW), true);
  assert.deepEqual(stoppedKeys([slot, slotOld], LIVE_NOW), ["L-gate"]);
});

test("a stopped item's current step is stopped at every stage, and its tooltip explains", () => {
  const stale = { state: "working", at: "2026-12-24T14:14:00Z" };
  const cases = [
    ["running", 1, "Engineer · stopped"],
    ["fixing", 1, "Fixing · stopped"],
    ["gate", 2, "Gate · stopped"],
    ["review", 3, "Review · stopped"],
    ["merging", 4, "Merge · stopped"],
  ];
  for (const [stage, idx, label] of cases) {
    const x = liveItem(stage, { live: stale });
    const s = flowSteps(x, LIVE_NOW)[idx];
    assert.equal(s.state, "stopped", stage);
    assert.equal(s.label, label, stage);
    assert.equal(agentRows([x], LIVE_NOW).length, 0, stage);
    const t = stepTip(x, s, LIVE_NOW);
    assert.equal(t.heading, `${x.key} · ${label}`, stage);
    assert.deepEqual(t.rows.find((r) => r[0] === "Worked"), ["Worked", "14m"], stage);
    assert.deepEqual(t.rows.find((r) => r[0] === "Reason"), ["Reason", `no live squad command since ${localTipTime(stale.at)}`], stage);
    assert.deepEqual(t.rows.find((r) => r[0] === "Hint"), ["Hint", stage === "merging"
      ? "omi_squad.py merge takes back an interrupted merge"
      : "omi_squad.py status shows how to resume"], stage);
    assert.equal(t.rows.some((r) => r[0] === "Elapsed"), false, stage);
    if (stage === "running") assert.deepEqual(t.rows.find((r) => r[0] === "Agent"), ["Agent", "eng-1"], stage);
  }
  for (const extra of [{ queued: true, stage: "merging" }, { rechecking: true, stage: "gate" }]) {
    const x = liveItem(extra.stage, { live: stale, ...extra });
    const s = flowSteps(x, LIVE_NOW)[4];
    assert.equal(s.state, "stopped");
    assert.equal(s.label, "Merge · stopped");
    assert.equal(agentRows([x], LIVE_NOW).length, 0);
    assert.deepEqual(stepTip(x, s, LIVE_NOW).rows.find((r) => r[0] === "Hint"),
      ["Hint", "omi_squad.py merge takes back an interrupted merge"]);
  }
});

test("a slot wait's current step is wait with no agent at gate and merging", () => {
  for (const [stage, idx, label] of [["gate", 2, "Gate · waiting for a slot"], ["merging", 4, "Merge · waiting for a slot"]]) {
    const x = liveItem(stage, { live: { state: "waiting_slot", at: "2026-12-24T14:19:30Z" } });
    const s = flowSteps(x, LIVE_NOW)[idx];
    assert.equal(s.state, "wait", stage);
    assert.equal(s.label, label, stage);
    assert.equal(s.agent, "", stage);
    assert.equal(agentRows([x], LIVE_NOW).length, 0, stage);
    const t = stepTip(x, s, LIVE_NOW);
    assert.equal(t.heading, `${x.key} · ${label}`, stage);
    assert.deepEqual(t.rows.find((r) => r[0] === "Reason"), ["Reason", "waits for a free gate slot"], stage);
    assert.deepEqual(t.rows.find((r) => r[0] === "Elapsed"), ["Elapsed", "20m"], stage);
    assert.equal(t.rows.some((r) => r[0] === "Hint"), false, stage);
  }
});

test("a slot wait outranks re-check, and queued outranks a slot wait", () => {
  // Catches: a re-check waiting for a slot reading `Merge · re-check · waiting for a slot`,
  // and a queued item with a waiting_slot sign losing its queue label.
  const freshSlot = { state: "waiting_slot", at: "2026-12-24T14:19:30Z" };
  const recheck = liveItem("gate", { rechecking: true, live: freshSlot, risk: "medium" });
  const s1 = flowSteps(recheck, LIVE_NOW)[4];
  assert.equal(s1.state, "wait");
  assert.equal(s1.label, "Merge · waiting for a slot");
  assert.equal(s1.agent, "");
  const q = liveItem("gate", { queued: true, live: freshSlot, risk: "medium" });
  const s2 = flowSteps(q, LIVE_NOW)[4];
  assert.equal(s2.state, "wait");
  assert.equal(s2.label, "Merge · in queue");
  const t2 = stepTip(q, s2, LIVE_NOW);
  assert.deepEqual(t2.rows.find((r) => r[0] === "Reason"), ["Reason", "waits for its turn to merge"]);
  assert.equal(t2.heading, `${q.key} · Merge · in queue · waiting`);
});

test("the stopped tooltip time is local, with the date before it when not from today", () => {
  // Catches: the tooltip printing UTC wall time (or the date check using UTC) on a non-UTC box.
  // Fixtures are built from local components, so the literal 14:02 holds in any time zone.
  const localIso = (y, mo, d, h, mi) => new Date(y, mo - 1, d, h, mi).toISOString();
  const todayAt = localIso(2026, 12, 24, 14, 2);
  const nowToday = new Date(2026, 11, 24, 15, 0).getTime();
  const today = liveItem("gate", { live: { state: "working", at: todayAt } });
  const stepToday = flowSteps(today, nowToday)[2];
  assert.equal(stepTip(today, stepToday, nowToday).rows.find((r) => r[0] === "Reason")[1], "no live squad command since 14:02");
  const otherAt = localIso(2026, 12, 23, 14, 2);
  const other = liveItem("gate", { live: { state: "working", at: otherAt }, stage_since: localIso(2026, 12, 23, 13, 0) });
  const stepOther = flowSteps(other, nowToday)[2];
  const reason = stepTip(other, stepOther, nowToday).rows.find((r) => r[0] === "Reason")[1];
  assert.equal(reason, "no live squad command since 2026-12-23 14:02");
});

test("a stopped tooltip points at merge while merging or queued, at status otherwise", () => {
  // Catches: telling main to run `status` for a merging or queued task, where `merge` is the resume.
  const stale = { state: "working", at: "2026-12-24T14:14:00Z" };
  const atMerging = liveItem("merging", { live: stale });
  const t1 = stepTip(atMerging, flowSteps(atMerging, LIVE_NOW)[4], LIVE_NOW);
  assert.deepEqual(t1.rows.find((r) => r[0] === "Hint"), ["Hint", "omi_squad.py merge takes back an interrupted merge"]);
  const queuedReview = liveItem("review", { live: stale, queued: true });
  const t2 = stepTip(queuedReview, flowSteps(queuedReview, LIVE_NOW)[4], LIVE_NOW);
  assert.deepEqual(t2.rows.find((r) => r[0] === "Hint"), ["Hint", "omi_squad.py merge takes back an interrupted merge"]);
  const atRunning = liveItem("running", { live: stale });
  const t3 = stepTip(atRunning, flowSteps(atRunning, LIVE_NOW)[1], LIVE_NOW);
  assert.deepEqual(t3.rows.find((r) => r[0] === "Hint"), ["Hint", "omi_squad.py status shows how to resume"]);
});

test("Worked is 0s when the last sign is before stage_since", () => {
  const x = liveItem("gate", { live: { state: "working", at: "2026-12-24T13:50:00Z" }, stage_since: "2026-12-24T14:00:00Z" });
  const t = stepTip(x, flowSteps(x, LIVE_NOW)[2], LIVE_NOW);
  assert.deepEqual(t.rows.find((r) => r[0] === "Worked"), ["Worked", "0s"]);
});

test("stepDetail shows no model, harness or account for a stopped step", () => {
  assert.deepEqual(stepDetail({ state: "stopped", model: "Opus 5.5 · high", harness: "claudecode", account: "acc" }), { model: "", harness: "", account: "" });
});

test("onlySignsChanged: a fresh sign time alone, nothing else moving", () => {
  // Catches: every 30s beat re-rendering the page (scroll jumps) although nothing visible changed.
  const a = liveItem("running");
  const b = { ...a, live: { state: "working", at: "2026-12-24T14:19:45Z" } };
  const prev = { generated_at: "2026-12-24T14:19:30Z", totals: { cost_usd: 1 }, items: [a] };
  const next = { generated_at: "2026-12-24T14:20:00Z", totals: { cost_usd: 1 }, items: [b] };
  assert.equal(onlySignsChanged(prev, next, LIVE_NOW), true);
  assert.equal(onlySignsChanged(null, next, LIVE_NOW), false);
  assert.equal(onlySignsChanged(undefined, next, LIVE_NOW), false);
});

test("onlySignsChanged is false when the stopped or slot-wait set moves", () => {
  // Catches: a task turning stopped (or resuming, or starting to wait) hidden by the no-render shortcut.
  const base = liveItem("running");
  const prev = { generated_at: "t0", totals: { cost_usd: 1 }, items: [base] };
  const turnedStopped = { ...base, live: { state: "working", at: "2026-12-24T14:16:00Z" } };
  assert.equal(onlySignsChanged(prev, { ...prev, generated_at: "t1", items: [turnedStopped] }, LIVE_NOW), false);
  const resumedPrev = { ...prev, items: [turnedStopped] };
  assert.equal(onlySignsChanged(resumedPrev, { ...prev, generated_at: "t1", items: [base] }, LIVE_NOW), false);
  const slotPrev = { ...prev, items: [{ ...base, live: { state: "working", at: "2026-12-24T14:19:00Z" } }] };
  const slotNext = { ...prev, generated_at: "t1", items: [{ ...base, live: { state: "waiting_slot", at: "2026-12-24T14:19:45Z" } }] };
  assert.equal(onlySignsChanged(slotPrev, slotNext, LIVE_NOW), false);
});

test("onlySignsChanged is false when anything but the signs changed", () => {
  // Catches: a status or total change swallowed by the shortcut, leaving a stale board.
  const a = liveItem("running");
  const prev = { generated_at: "t0", totals: { cost_usd: 1 }, items: [a] };
  const moved = { ...a, status: "in_review", live: { state: "working", at: "2026-12-24T14:19:45Z" } };
  assert.equal(onlySignsChanged(prev, { ...prev, generated_at: "t1", items: [moved] }, LIVE_NOW), false);
  const retotals = { ...prev, generated_at: "t1", totals: { cost_usd: 2 }, items: [{ ...a, live: { state: "working", at: "2026-12-24T14:19:45Z" } }] };
  assert.equal(onlySignsChanged(prev, retotals, LIVE_NOW), false);
});

test("diffSnapshots leaves live out of the compare", () => {
  // Catches: a fresh sign every 30s flashing every card.
  const a = liveItem("running");
  const b = { ...a, live: { state: "working", at: "2026-12-24T14:19:45Z" } };
  assert.deepEqual(diffSnapshots({ items: [a] }, { items: [b] }), { added: [], moved: [], changed: [] });
  const c = { ...a, live: null };
  assert.deepEqual(diffSnapshots({ items: [a] }, { items: [c] }).changed, []);
});

const pad2 = (n) => String(n).padStart(2, "0");
const localTipTime = (iso) => { const d = new Date(iso); return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`; };

test("the detail panel layers above sticky headers and its toast above the panel", async () => {
  const { readFile } = await import("node:fs/promises");
  const css = await readFile(new URL("../../../../scripts/omi_board/web/app.css", import.meta.url), "utf8");
  const z = (sel) => {
    const m = css.match(new RegExp("^" + sel.replace(/[.*+?^${}()|[\]\\>]/g, "\\$&") + " \\{[^}]*?z-index:\\s*(\\d+)", "m"));
    assert.ok(m, `${sel} has no z-index`);
    return Number(m[1]);
  };
  const panel = z(".panel"), scrim = z(".scrim"), toast = z(".toast"), tip = z(".tip");
  assert.ok(panel > scrim, "panel > scrim");
  for (const sel of [".set-wrap .tabs", ".pcol > header"]) assert.ok(scrim > z(sel), `scrim > ${sel}`);
  assert.ok(toast > panel, "toast > panel");
  assert.ok(tip > toast, "tip > toast");
});

test("pipelineItems and columns keep only task kinds", () => {
  const items = [it("T", { stage: "running" }), it("C", { kind: "change", stage: "running" }), it("N", { kind: "nfr", status: "blocked" })];
  assert.deepEqual(pipelineItems(items).map((x) => x.key), ["T"]);
  assert.equal(Object.values(columns(items)).flat().some((x) => x.kind !== "task"), false);
});

test("a group is in no column and no pipeline row, its sub-tasks are", () => {
  const group = it("OMI-5", { status: "in_progress", stage: "running", sub_tasks: ["OMI-6", "OMI-7"] });
  const s1 = it("OMI-6", { parent: "OMI-5", status: "in_progress", stage: "running" });
  const s2 = it("OMI-7", { parent: "OMI-5", status: "todo", stage: "ready" });
  const plain = it("OMI-8", { status: "todo", sub_tasks: [] });
  const items = [group, s1, s2, plain];
  assert.equal(isGroup(group), true);
  assert.equal(isGroup(plain), false);
  assert.equal(isGroup(s1), false);
  const c = columns(items);
  assert.equal(Object.values(c).flat().some((x) => x.key === "OMI-5"), false);
  assert.deepEqual(c.in_progress.map((x) => x.key), ["OMI-6"]);
  assert.deepEqual(c.ready.map((x) => x.key), ["OMI-7", "OMI-8"]);
  assert.deepEqual(pipelineItems(items).map((x) => x.key), ["OMI-6"]);
});

test("footer rows do not clip focus and labels have their own span", async () => {
  const { readFile } = await import("node:fs/promises");
  const css = await readFile(new URL("../../../../scripts/omi_board/web/app.css", import.meta.url), "utf8");
  const js = await boardSources();
  assert.doesNotMatch(css, /\.(flow|who)\s*\{[^}]*overflow:\s*hidden/);
  assert.match(js, /class="lbl"/);
  assert.doesNotMatch(js, /histAt/);
});

test("collapsed selectors stay scoped to the sidebar or the hierarchy chevron", async () => {
  const { readFile } = await import("node:fs/promises");
  const css = (await readFile(new URL("../../../../scripts/omi_board/web/app.css", import.meta.url), "utf8"))
    .replace(/\/\*[\s\S]*?\*\//g, "");
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([ , sel, body]) => {
    const parts = [];
    let depth = 0, cur = "";
    for (const ch of sel) {
      if (ch === "(") depth++;
      if (ch === ")") depth--;
      if (ch === "," && depth === 0) { parts.push(cur.trim()); cur = ""; }
      else cur += ch;
    }
    if (cur.trim()) parts.push(cur.trim());
    return { selectors: parts, body };
  });
  for (const { selectors } of rules) {
    for (const s of selectors) {
      if (/\.collapsed[\s>]/.test(s)) {
        assert.ok(
          s.startsWith(".shell.collapsed .side ") || s.startsWith(".hrow.collapsed > "),
          `unscoped collapsed selector: ${s}`,
        );
      }
    }
  }
  const hidden = new Set();
  for (const { selectors, body } of rules) {
    if (!/display:\s*none/.test(body)) continue;
    for (const s of selectors) {
      for (const cls of [".lbl", ".txt"]) {
        if (s.includes(cls)) {
          assert.ok(s.startsWith(".shell.collapsed .side "), `${cls} hidden outside sidebar: ${s}`);
          hidden.add(cls);
        }
      }
    }
  }
  assert.deepEqual([...hidden].sort(), [".lbl", ".txt"]);
  assert.match(css, /\.shell\.collapsed\s*\{[^}]*grid-template-columns/);
});

test("quota rows share one grid, the time left does not wrap, and the old bar rules are gone", async () => {
  // Catches: unaligned quota columns, a wrapping time left, or leftover rules from the old bar markup.
  const { readFile } = await import("node:fs/promises");
  const css = await readFile(new URL("../../../../scripts/omi_board/web/app.css", import.meta.url), "utf8");
  assert.match(css, /\.qrow\s*\{[^}]*grid-template-columns:\s*40px minmax\(48px,\s*1fr\) 38px 56px/);
  assert.match(css, /\.qr\s*\{[^}]*white-space:\s*nowrap/);
  assert.doesNotMatch(css, /\.bars\s*\{/);
  assert.doesNotMatch(css, /\.bar \.rst\s*\{/);
  assert.doesNotMatch(css, /\.set-wrap td \.bar/);
  assert.doesNotMatch(css, /^\.bar(?![-\w])/m);
  assert.match(css, /\.progress \.bar\s*\{/);
});

test("the parent status and progress bar have the prototype's new CSS rules", async () => {
  const { readFile } = await import("node:fs/promises");
  const css = await readFile(new URL("../../../../scripts/omi_board/web/app.css", import.meta.url), "utf8");
  for (const token of ["--st-ready", "--st-dep", "--st-qc: #39c5cf"]) assert.ok(css.includes(token), token);
  for (const rule of [
    /\.s-ready\s*\{\s*--c:\s*var\(--st-ready\)/, /\.s-dep\s*\{\s*--c:\s*var\(--st-dep\)/, /\.s-in_qc\s*\{\s*--c:\s*var\(--st-qc\)/,
    /\.pill\.s-dep \.d\s*\{[^}]*border:[^}]*dashed/,
    /\.hrow \.pbar\s*\{[^}]*grid-column:\s*span 2/,
    /\.pbar \.ptrack\s*\{/, /\.pbar \.pseg\.pkids\s*\{/, /\.pbar \.pseg\.pstep\s*\{/,
    /\.pbar \.pfull\s*\{/, /\.pbar \.ppart\s*\{/, /\.pbar \.pnow\s*\{[^}]*pulse/, /\.pbar \.ptxt\s*\{/,
    /@media \(prefers-reduced-motion: reduce\)\s*\{[\s\S]*?\.pbar \.pnow\s*\{\s*animation:\s*none/,
    /body:has\(\.tab\[data-view="feedback"\]\[aria-current="page"\]\) \.topbar \.repo\s*\{[^}]*visibility:\s*hidden/,
  ]) assert.match(css, rule, String(rule));
  assert.doesNotMatch(css, /\.v-feedback \.topbar \.search/);
});

test("the Kanban CSS has five columns, waits and needs-main", async () => {
  const { readFile } = await import("node:fs/promises");
  const css = await readFile(new URL("../../../../scripts/omi_board/web/app.css", import.meta.url), "utf8");
  assert.match(css, /\.board\.five\s*\{[^}]*repeat\(5,\s*minmax\(200px,\s*1fr\)\)/);
  assert.match(css, /\.col\.dep header \.d\s*\{[^}]*dashed/);
  assert.match(css, /\.card \.waits\s*\{/);
  assert.match(css, /\.card \.waits b\s*\{/);
  assert.match(css, /\.badge\.needs-main\s*\{/);
});

const QC_NOW = Date.parse("2026-12-30T15:00:00Z");
const QC_AGENT = {
  slot: "senior-qc-1", profile: "senior-qc-1", model: "claude-opus-5-5", effort: "high",
  harness: "claudecode", account: "acc", outcome: "running", at: "2026-12-30T14:56:00Z",
};
const qcItem = (o = {}) => it("OMI-327", {
  kind: "chore", labels: ["quality-control"], status: "in_progress", stage: "running",
  stage_since: "2026-12-30T14:40:00Z", agents: { quality: QC_AGENT },
  live: { state: "working", at: "2026-12-30T14:59:45Z", done: 14, total: 36 }, ...o,
});

test("agentRows gives the quality slot only once Check began and the item is live", () => {
  // Catches: a quality control without a name in the squad chips, or one named while still preparing.
  assert.deepEqual(agentRows([qcItem()], QC_NOW), [{ agent: "senior-qc-1", key: "OMI-327", stage: "running", model: "Opus 5.5 · high" }]);
  const prepare = qcItem({ agents: { quality: { ...QC_AGENT, at: "2026-12-23T10:00:00Z" } }, live: null });
  assert.deepEqual(agentRows([prepare], QC_NOW), []);
  const stopped = qcItem({ live: { state: "working", at: "2026-12-30T14:58:00Z", done: 14, total: 36 } });
  assert.deepEqual(agentRows([stopped], QC_NOW), []);
  assert.deepEqual(agentRows([qcItem({ stage: "review", status: "in_review", agents: {}, live: null })], QC_NOW), []);
});

test("onlySignsChanged is false when a sign's done or total changed", () => {
  // Catches: a criterion count going up hidden by the no-render shortcut.
  const base = liveItem("running", { live: { state: "working", at: "2026-12-24T14:19:00Z", done: 14, total: 36 } });
  const prev = { generated_at: "t0", totals: { cost_usd: 1 }, items: [base] };
  const beat = (o) => ({ ...prev, generated_at: "t1", items: [{ ...base, live: { ...base.live, at: "2026-12-24T14:19:45Z", ...o } }] });
  assert.equal(onlySignsChanged(prev, beat({}), LIVE_NOW), true);
  assert.equal(onlySignsChanged(prev, beat({ done: 15 }), LIVE_NOW), false);
  assert.equal(onlySignsChanged(prev, beat({ total: 37 }), LIVE_NOW), false);
});

test("a quality pill is In QC with the count and the qc colour", () => {
  const item = qcItem();
  assert.match(pill(item, item.stage_since, QC_NOW), /class="pill s-in_qc[^"]*"><span class="d"><\/span>In QC · 14 \/ 36<\/span>/);
  const plain = pill({ ...item, live: { ...item.live, done: null, total: null } }, item.stage_since, QC_NOW);
  assert.match(plain, /class="pill s-in_qc[^"]*"><span class="d"><\/span>In QC<\/span>/);
  assert.doesNotMatch(plain, /\d+ \/ \d+/);
});

test("a quality pill with a sign older than 90 s is stopped and not active", () => {
  // Catches: a cut-off quality run still pulsing active or hiding that it stopped.
  const item = qcItem({ live: { state: "working", at: "2026-12-30T14:58:00Z", done: 14, total: 36 } });
  const html = pill(item, item.stage_since, QC_NOW);
  assert.match(html, /class="pill s-in_qc\s*"/);
  assert.doesNotMatch(html, /active/);
  assert.match(html, /In QC · 14 \/ 36 · stopped/);
});

test("a quality chore that is not running on shows its own status, not In QC", () => {
  // Catches: a done, cancelled, ready or blocked quality chore still wearing the In QC pill.
  const cases = [
    [{ status: "done", stage: "done" }, /class="pill s-done[^"]*".*>Done/],
    [{ status: "cancelled", stage: null }, /class="pill s-cancelled[^"]*".*>Cancelled/],
    [{ status: "todo", stage: "ready" }, /class="pill s-ready[^"]*".*>Ready/],
    [{ status: "blocked", stage: "running" }, /class="pill s-blocked[^"]*".*>Blocked/],
  ];
  for (const [patch, want] of cases) {
    const html = pill(qcItem(patch), patch.stage, QC_NOW);
    assert.match(html, want, JSON.stringify(patch));
    assert.doesNotMatch(html, /In QC/, JSON.stringify(patch));
  }
});

test("quality control has the prototype's badge and bar CSS", async () => {
  const { readFile } = await import("node:fs/promises");
  const css = await readFile(new URL("../../../../scripts/omi_board/web/app.css", import.meta.url), "utf8");
  assert.match(css, /--qc:\s*var\(--st-qc\)/);
  assert.match(css, /\.badge\.qcb\s*\{[^}]*color:\s*var\(--qc\)/);
  assert.match(css, /\.qbar\s*\{[^}]*width:\s*90px;\s*height:\s*6px/);
  assert.match(css, /\.qbar i\s*\{[^}]*background:\s*var\(--qc\)/);
});
