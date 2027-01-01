// Pure page logic for the omi-board web view. No DOM access.

import { shownStatus } from "./labels.js";
import { isQuality, qualityStarted, qualitySteps } from "./quality_flow.js";

export const ACTIVE_STAGES = ["running", "fixing", "gate", "review", "merging"];
export const COLUMNS = ["ready", "waiting", "in_progress", "in_review", "blocked"];
export const STEPS = [["ready", "Ready"], ["running", "Engineer"], ["gate", "Gate"], ["review", "Review"], ["merging", "Merge"], ["done", "Done"]];

const WHY = { gate: "gate failed", review: "review findings", merging: "merge conflict or failed re-check" };

const MERGING_INDEX = STEPS.findIndex(([id]) => id === "merging");

function stepIndex(item) {
  if (item.rechecking || item.queued) return MERGING_INDEX;
  const at = item.stage === "waiting" ? item.stage_before : item.stage;
  const stage = at === "fixing" ? "running" : at;
  const i = STEPS.findIndex(([id]) => id === stage);
  if (i >= 0) return i;
  if (item.status === "done") return STEPS.length - 1;
  return item.status === "blocked" ? 1 : 0;
}

const reviewSkipped = (item) => {
  const atReview = item.stage === "review" || (item.stage === "waiting" && item.stage_before === "review");
  return item.risk !== "medium" && item.risk !== "high" && !(item.trail || {}).review && !atReview;
};

const FILTER_FIELDS = ["milestone", "kind", "status", "priority", "risk"];

function inFilter(x, filter) {
  if (!filter) return true;
  if (filter.hideDone && isClosed(x)) return false;
  return FILTER_FIELDS.every((k) => !filter[k]?.length || filter[k].includes(k === "status" ? shownStatus(x) : x[k]));
}

export function filterItems(items, { repo = null, text = "", filter = null } = {}) {
  const q = (text || "").toLowerCase();
  const ok = (x) =>
    (!repo || x.repo === repo) && inFilter(x, filter) &&
    (!q || x.key.toLowerCase().includes(q) || (x.title || "").toLowerCase().includes(q));
  const matched = new Set(items.filter(ok).map((x) => x.key));
  const keep = new Set(matched);
  const byKey = new Map(items.map((x) => [x.key, x]));
  for (const x of items) {
    if (!matched.has(x.key)) continue;
    for (let p = x.parent; p && !keep.has(p) && byKey.has(p); p = byKey.get(p).parent) keep.add(p);
  }
  return items.filter((x) => keep.has(x.key));
}

export function exactKey(items, text) {
  const q = (text || "").trim().toLowerCase();
  return q ? items.find((x) => x.key.toLowerCase() === q)?.key ?? null : null;
}

export const TASK_KINDS = ["task", "bug", "chore"];

export const containerDone = (item) => item.status === "done";
export const isGroup = (x) => Boolean(x.sub_tasks?.length);

export function columns(items) {
  const out = Object.fromEntries(COLUMNS.map((c) => [c, []]));
  for (const x of items) {
    if (!TASK_KINDS.includes(x.kind) || isGroup(x)) continue;
    const status = shownStatus(x);
    if (out[status]) out[status].push(x);
  }
  return out;
}

export function pipelineItems(items) {
  return items
    .filter((x) => TASK_KINDS.includes(x.kind) && !isGroup(x) && (ACTIVE_STAGES.includes(x.stage) || x.status === "blocked"))
    .map((x, i) => ({ x, i }))
    .sort((a, b) =>
      (b.x.status === "blocked") - (a.x.status === "blocked") || stepIndex(b.x) - stepIndex(a.x) || a.i - b.i)
    .map(({ x }) => x);
}

export const isWaiting = (item) => item.stage === "waiting";
export const isClosed = (item) => item.status === "done" || item.status === "cancelled";

// A sign is stale after 90s with no write (30s cadence, three misses). No sign at all means
// an older squad: the item reads as today and is never stopped or waiting for a slot.
export const STALE_MS = 90000;
const liveAt = (item) => (item.live?.at ? Date.parse(item.live.at) : NaN);
export function isStopped(item, nowMs = Date.now()) {
  if (!item.live || item.status === "blocked" || !ACTIVE_STAGES.includes(item.stage)) return false;
  const at = liveAt(item);
  return Number.isFinite(at) && nowMs - at > STALE_MS;
}
export function waitsForSlot(item, nowMs = Date.now()) {
  return Boolean(item.live?.state === "waiting_slot" && item.status !== "blocked" && ACTIVE_STAGES.includes(item.stage) && !isStopped(item, nowMs));
}
export function stoppedKeys(items, nowMs = Date.now()) {
  return (items || []).filter((x) => isStopped(x, nowMs)).map((x) => x.key);
}
export function slotWaitKeys(items, nowMs = Date.now()) {
  return (items || []).filter((x) => waitsForSlot(x, nowMs)).map((x) => x.key);
}

// True when prev and next are the same snapshot but for `generated_at` and the items'
// `live` signs (except their done/total counts), and the stopped and slot-waiting keys
// are the same at `nowMs`: a beat every 30s must not re-render the page (scroll jumps),
// but a task that turns stopped, resumes, starts waiting for a slot, or reports a new
// criterion count must. False without prev.
export function onlySignsChanged(prev, next, nowMs = Date.now()) {
  if (!prev || !next) return false;
  const { generated_at: _p, items: _pi, ...prevRest } = prev;
  const { generated_at: _n, items: _ni, ...nextRest } = next;
  if (JSON.stringify(prevRest) !== JSON.stringify(nextRest)) return false;
  const withoutLive = (x) => { const { live, ...rest } = x || {}; return rest; };
  if (JSON.stringify((prev.items || []).map(withoutLive)) !== JSON.stringify((next.items || []).map(withoutLive))) return false;
  const sameKeys = (a, b) => a.length === b.length && a.every((k, i) => k === b[i]);
  const counts = (items) => JSON.stringify((items || []).map((x) => [x?.live?.done ?? null, x?.live?.total ?? null]));
  return sameKeys(stoppedKeys(prev.items, nowMs), stoppedKeys(next.items, nowMs))
    && sameKeys(slotWaitKeys(prev.items, nowMs), slotWaitKeys(next.items, nowMs))
    && counts(prev.items) === counts(next.items);
}

// The text of the amber pill: an item stopped where main must act, with the time since it stopped.
export function waitingLabel(item, nowMs) {
  const t = elapsed(item.stage_since, nowMs);
  return t ? `needs main · ${t}` : "needs main";
}

export function modelLabel(model) {
  const m = /^claude-([a-z]+)-(\d+)-(\d+)(?:-\d+)?(?:\[[^\]]*\])?$/.exec(model || "");
  if (m) return `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}.${m[3]}`;
  return /^[a-z]+$/.test(model || "") ? model[0].toUpperCase() + model.slice(1) : model || "";
}

export const modelOf = (a) => (a ? `${modelLabel(a.model)} · ${a.effort}` : "");

export const HARNESS_CHIPS = {
  claudecode: { mono: "CC", color: "#d97757" },
  codex: { mono: "CX", color: "#10a37f" },
  "gemini-cli": { mono: "GM", color: "#4c8dff" },
  opencode: { mono: "OC", color: "#6366f1" },
};
export function harnessChip(name) {
  return HARNESS_CHIPS[name] || { mono: name.slice(0, 2).toUpperCase(), color: "var(--text-muted)" };
}

export function agentRows(items, nowMs = Date.now()) {
  const rows = [];
  for (const x of pipelineItems(items)) {
    if (x.status === "blocked" || x.queued || isStopped(x, nowMs) || waitsForSlot(x, nowMs)) continue;
    const ag = x.agents || {};
    let agent, model;
    if (isQuality(x)) [agent, model] = qualityStarted(x) ? [ag.quality?.slot, modelOf(ag.quality)] : [null, ""];
    else if (x.stage === "running" || x.stage === "fixing") [agent, model] = [ag.engineer?.slot, modelOf(ag.engineer)];
    else if (x.stage === "review") [agent, model] = [ag.review?.slot, modelOf(ag.review)];
    else [agent, model] = ["gate", "script"];
    if (agent) rows.push({ agent, key: x.key, stage: x.stage, model });
  }
  return rows.sort((a, b) => (a.agent < b.agent ? -1 : a.agent > b.agent ? 1 : 0));
}

// The strip's chips: one per running row, in row order; a single idle chip (no agent) when nothing runs.
export function stripChips(rows) {
  return rows.length ? rows.map((row) => ({ agent: row.agent, row })) : [{ agent: null, row: null }];
}

export function elapsed(sinceIso, nowMs) {
  if (!sinceIso) return "";
  const s = Math.max(0, Math.floor((nowMs - Date.parse(sinceIso)) / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

export function money(usd) {
  return `$${(usd || 0).toFixed(2)}`;
}

export function runCost(run) {
  return run.cost_usd == null && run.outcome !== "running" ? "unpriced" : money(run.cost_usd);
}

export function flowSteps(item, nowMs) {
  if (isQuality(item)) return qualitySteps(item, nowMs);
  const cur = stepIndex(item);
  const trail = item.trail || {};
  const ag = item.agents || {};
  const active = ACTIVE_STAGES.includes(item.stage);
  const entered = (i) => {
    const id = STEPS[i][0];
    return id === "running" ? trail.running || trail.fixing : trail[id];
  };
  const stopped = isStopped(item, nowMs);
  // Order stopped, then queued, then slot, then re-check: a queued item never reads as a slot
  // wait, and a re-check that waits for a slot reads as the slot wait.
  const slotWait = !stopped && !item.queued && waitsForSlot(item, nowMs);
  return STEPS.map(([id, label], i) => {
    const skipped = id === "review" && reviewSkipped(item);
    const isCur = i === cur;
    const baseState = skipped ? "skipped" : i < cur ? "done" : i > cur ? "todo"
      : isCur && stopped ? "stopped"
      : item.queued && id === "merging" ? "wait"
      : isCur && slotWait ? "wait"
      : item.status === "blocked" ? "fail" : isWaiting(item) ? "wait" : "now";
    const step = {
      id, label, agent: "", profile: "", model: "", harness: "", account: "", duration: "", sentBack: (item.reworks || {})[id] || 0,
      state: baseState,
    };
    if (skipped) step.sentBack = 0;
    if (id === "running" && item.stage === "fixing") step.label = "Fixing";
    if (id === "merging" && isCur && !stopped && !slotWait) {
      if (item.rechecking) step.label = "Merge · re-check";
      else if (item.queued) step.label = "Merge · in queue";
    }
    if (isCur && stopped) step.label = `${id === "merging" ? "Merge" : step.label} · stopped`;
    else if (isCur && slotWait) step.label = `${id === "merging" ? "Merge" : step.label} · waiting for a slot`;
    const a = skipped ? null : id === "running" ? ag.engineer : id === "review" ? ag.review : null;
    if (a) {
      step.agent = a.slot;
      step.profile = a.profile || "";
      step.model = modelOf(a);
      step.harness = a.harness || "";
      step.account = a.account || "";
      if (a.outcome === "running" && !active) step.interrupted = true;
    } else if (id === "gate" || id === "merging") {
      step.agent = "script";
      step.model = "script";
    }
    if (isCur && slotWait) { step.agent = ""; step.model = ""; step.profile = ""; step.harness = ""; step.account = ""; }
    if (step.state === "done" && entered(i)) {
      let next = i + 1;
      while (next < STEPS.length && STEPS[next][0] === "review" && reviewSkipped(item)) next += 1;
      if (next < STEPS.length && entered(next)) step.duration = elapsed(entered(i), Date.parse(entered(next)));
    }
    return step;
  });
}

// The model, harness and account shown under a step: only while it runs or has failed, and never the script's "model".
export function stepDetail(step) {
  if (!["now", "fail", "wait"].includes(step.state)) return { model: "", harness: "", account: "" };
  return {
    model: step.model && step.model !== "script" ? step.model : "",
    harness: step.harness || "",
    account: step.account || "",
  };
}

const pad2 = (n) => String(n).padStart(2, "0");
// The last sign in local time: `14:02`, with the date before it when it is not from today.
function liveTime(iso, nowMs) {
  const d = new Date(iso);
  const time = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  const n = new Date(nowMs ?? Date.now());
  return d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate()
    ? time : `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${time}`;
}

// The tooltip of a step: heading, task title, label/value rows (empty ones left out) and the rework breakdown.
export function stepTip(item, step, nowMs) {
  const script = step.model === "script";
  const isMergeTip = step.id === "merging";
  const stopped = step.state === "stopped";
  const slotWait = step.state === "wait" && !item.queued && waitsForSlot(item, nowMs);
  const reason = stopped ? `no live squad command since ${liveTime(item.live.at, nowMs)}`
    : isMergeTip && item.queued ? "waits for its turn to merge"
    : slotWait ? "waits for a free gate slot"
    : isMergeTip && item.rechecking ? "develop moved: the gate runs again on the rebased branch"
    : isWaiting(item) ? "needs main" : "";
  const rows = [
    ["Agent", script ? "script (no model)" : step.agent],
    ...(script ? [] : [["Profile", step.profile], ["Model", step.model], ["Harness", step.harness], ["Account", step.account]]),
    stopped ? ["Worked", elapsed(item.stage_since, Date.parse(item.live.at))] : ["Elapsed", elapsed(item.stage_since, nowMs)],
    ["Reason", reason],
    ...(stopped ? [["Hint", item.stage === "merging" || item.queued || item.rechecking
      ? "omi_squad.py merge takes back an interrupted merge"
      : "omi_squad.py status shows how to resume"]] : []),
  ].filter((r) => r[1]);
  const suffix = step.state === "fail" ? " · blocked" : step.state === "wait" && !slotWait ? " · waiting" : "";
  return {
    heading: `${item.key} · ${step.label}${suffix}`,
    title: item.title,
    rows,
    rework: reworkSummary(item).parts.map((p) => `${p.n}× ${p.why}`).join(" · "),
  };
}

export function reworkSummary(item) {
  const parts = [];
  let total = 0;
  let farthest = null;
  for (const stage of ["gate", "review", "merging"]) {
    const n = (item.reworks || {})[stage] || 0;
    if (!n) continue;
    total += n;
    parts.push({ stage, n, why: WHY[stage] });
    const idx = STEPS.findIndex(([id]) => id === stage);
    if (farthest === null || idx > farthest) farthest = idx;
  }
  return { total, farthest, parts };
}

export function diffSnapshots(prev, next) {
  const out = { added: [], moved: [], changed: [] };
  if (!prev) return out;
  const list = (s) => (Array.isArray(s) ? s : s.items);
  // `live` ticks every 30s; leaving it out keeps a new sign from flashing every card.
  const withoutLive = (x) => { const { live, ...rest } = x || {}; return rest; };
  const old = new Map(list(prev).map((x) => [x.key, x]));
  for (const x of list(next)) {
    const o = old.get(x.key);
    if (!o) out.added.push(x.key);
    else if (o.status !== x.status) out.moved.push(x.key);
    else if (JSON.stringify(withoutLive(o)) !== JSON.stringify(withoutLive(x))) out.changed.push(x.key);
  }
  return out;
}

const SEVERITY_ORDER = ["risk", "nit", "q"];

// Unhandled findings: filtered by repo and severity, risk before nit before q (others last), then oldest first.
export function findingRows(findings, { repo = null, severity = null } = {}) {
  const rank = (f) => { const i = SEVERITY_ORDER.indexOf(f.severity); return i < 0 ? SEVERITY_ORDER.length : i; };
  return findings
    .filter((f) => (!repo || f.repo === repo) && (!severity || f.severity === severity))
    .sort((a, b) => rank(a) - rank(b) || (a.created_at || "").localeCompare(b.created_at || ""));
}

export function findingCounts(findings) {
  return { open: findings.filter((f) => f.status === "open").length, planned: findings.filter((f) => f.status === "planned").length };
}

// The rail tab to show: the saved choice when valid, else Quota.
export const railTab = (saved) => (["quota", "activity", "history"].includes(saved) ? saved : "quota");
