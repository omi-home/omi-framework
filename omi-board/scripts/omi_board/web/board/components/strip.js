import { agentRows, flowSteps, money, pipelineItems, reworkSummary, stepDetail, harnessChip, stripChips, isWaiting } from "../model/board.js";
import { STEP_COLOR, STEP_ICON, STATUS_LABEL, isLeaf } from "../model/labels.js";
import { esc } from "../../shared/model/html.js";
import { clock, costOf } from "./fragments.js";

export const CHEVRON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg>';
export const TIP = 'tabindex="0" aria-describedby="tip"';

export function stripShellHtml() {
  return `<div class="ph"><button class="tog" id="squad-tog" aria-controls="squad-body">${CHEVRON}</button><span class="hinfo"></span></div><div class="body" id="squad-body"></div>`;
}

export function flow(item, nowMs) {
  const steps = flowSteps(item, nowMs);
  const blocked = item.status === "blocked";
  const cur = steps.findIndex((s) => s.state === "now" || s.state === "fail" || s.state === "wait");
  let html = "";
  steps.forEach((s, i) => {
    if (i) html += `<span class="link ${i <= cur ? (i === cur && !blocked && steps[cur].state !== "wait" ? "now" : "done") : ""}"></span>`;
    const liveStep = s.state === "now" || s.state === "fail" || s.state === "wait";
    const sent = s.sentBack ? `<span class="rwn" title="sent back ${s.sentBack}×">↺${s.sentBack}</span>` : "";
    const icon = s.state === "skipped" ? "–" : s.state === "done" ? STEP_ICON.done : s.state === "fail" ? "!" : s.state === "wait" ? "‖" : STEP_ICON[s.id];
    let extra = "";
    if (liveStep) {
      const h = stepDetail(s).harness;
      const chip = h ? harnessChip(h) : null;
      extra = `<span class="meta"><span class="slot">${esc(s.agent)}</span> <span data-since="${esc(item.stage_since || "")}">${clock(item.stage_since)}</span></span>` +
        (chip ? `<span class="hdot" style="--hc:${chip.color}" aria-hidden="true">${esc(chip.mono)}</span>` : "");
    }
    if (s.state === "skipped") extra = '<span class="meta">not needed</span>';
    const titleAttr = s.state === "skipped" ? ' title="low risk: no review"' : "";
    html += `<span class="step ${s.state === "todo" ? "" : s.state}"${titleAttr} ${liveStep ? `${TIP} data-tip="${esc(item.key)}"` : ""}><span class="n">${icon}${sent}</span><span class="lbl">${esc(s.label + (s.state === "fail" ? " · blocked" : ""))}</span>${extra}</span>`;
  });
  const color = blocked ? "var(--st-blocked)" : steps[cur]?.state === "wait" ? "var(--st-waiting)" : STEP_COLOR[steps[cur]?.id] || "var(--accent)";
  return `<div class="flow" style="--c:${color}">${html}</div>`;
}

export function renderStripHtml(snap, { nowMs = Date.now() } = {}) {
  const items = snap.items;
  const tasks = items.filter(isLeaf);
  const counts = Object.fromEntries(Object.keys(STATUS_LABEL).map((c) => [c, tasks.filter((t) => t.status === c).length]));
  const piped = pipelineItems(tasks);
  const flight = [...piped, ...tasks.filter((x) => isWaiting(x) && !piped.includes(x))];
  const pipes = flight.map((x) => {
    const n = reworkSummary(x).total;
    return `<div class="pipe" data-key="${esc(x.key)}">
      <div class="who"><span class="k mono" ${TIP} data-tip="${esc(x.key)}">${esc(x.key)}</span>${isWaiting(x) ? '<span class="badge waiting">waiting</span>' : ""}${x.risk === "high" || x.risk === "medium" ? `<span class="badge ${x.risk}">${x.risk}</span>` : ""}${n ? `<span class="badge rw">↺ ${n}</span>` : ""}</div>
      ${flow(x, nowMs)}<span class="cost">${money(costOf(x))}</span></div>`;
  }).join("");
  const agents = stripChips(agentRows(tasks)).map(({ agent, row }) => row
    ? `<span class="chip"><span class="chip-slot">${esc(agent)}</span> <b class="mono">${esc(row.key)}</b></span>`
    : '<span class="chip faint">idle</span>').join("");
  const q = snap.queue.map((e) => e.key);
  const t = snap.totals;
  const counted = tasks.filter((x) => x.status !== "cancelled");
  const pct = counted.length ? (100 * counts.done) / counted.length : 0;
  const hinfo = `
      <span class="ttl">Squad · ${flight.length} in flight</span>
      <span class="agents">${agents}</span>
      <span class="faint">queue ${q.length ? q.map(esc).join(", ") : "—"}</span>
      <span class="faint">today ${money(t.today_cost_usd)} · total ${money(t.cost_usd)}</span>
      <span class="progress"><span class="bar"><i style="width:${pct}%"></i></span><span class="txt">${counts.done} / ${counted.length} done</span></span>`;
  return { hinfo, body: pipes || '<div class="idle">Squad is idle</div>' };
}
