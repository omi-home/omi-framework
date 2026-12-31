import { agentRows, flowSteps, isStopped, money, pipelineItems, reworkSummary, stepDetail, stoppedKeys, harnessChip, stripChips, waitsForSlot, isWaiting } from "../model/board.js";
import { isQuality, QC_ICON } from "../model/quality_flow.js";
import { STEP_COLOR, STEP_ICON, STATUS_LABEL, isLeaf } from "../model/labels.js";
import { esc } from "../../shared/model/html.js";
import { clock, costOf, stoppedClock } from "./fragments.js";

export const CHEVRON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg>';
export const TIP = 'tabindex="0" aria-describedby="tip"';

export function stripShellHtml() {
  return `<div class="ph"><button class="tog" id="squad-tog" aria-controls="squad-body">${CHEVRON}</button><span class="hinfo"></span></div><div class="body" id="squad-body"></div>`;
}

export function flow(item, nowMs) {
  const steps = flowSteps(item, nowMs);
  const quality = isQuality(item);
  const blocked = item.status === "blocked";
  const cur = steps.findIndex((s) => s.state === "now" || s.state === "fail" || s.state === "wait" || s.state === "stopped");
  let html = "";
  steps.forEach((s, i) => {
    if (i) html += `<span class="link ${i <= cur ? (i === cur && !blocked && steps[cur].state !== "wait" && steps[cur].state !== "stopped" ? "now" : "done") : ""}"></span>`;
    const liveStep = s.state === "now" || s.state === "fail" || s.state === "wait" || s.state === "stopped";
    const slotWait = s.state === "wait" && !item.queued && waitsForSlot(item, nowMs);
    const sent = s.sentBack ? `<span class="rwn" title="sent back ${s.sentBack}×">↺${s.sentBack}</span>` : "";
    const icon = s.state === "skipped" ? "–" : s.state === "done" ? STEP_ICON.done : s.state === "fail" ? "!" : s.state === "stopped" ? "■" : s.state === "wait" ? "‖" : (quality && QC_ICON[s.id]) || STEP_ICON[s.id];
    let extra = "";
    if (liveStep) {
      if (s.state === "stopped") {
        const kept = quality && s.count ? ` · ${s.count.done} / ${s.count.total} kept` : "";
        extra = `<span class="meta">after ${stoppedClock(item)}${kept}</span>`;
      } else if (slotWait) {
        extra = `<span class="meta"><span data-since="${esc(item.stage_since || "")}">${clock(item.stage_since)}</span></span>`;
      } else {
        const h = stepDetail(s).harness;
        const chip = h ? harnessChip(h) : null;
        extra = `<span class="meta">${s.agent ? `<span class="slot">${esc(s.agent)}</span> ` : ""}<span data-since="${esc(item.stage_since || "")}">${clock(item.stage_since)}</span></span>` +
          (chip ? `<span class="hdot" style="--hc:${chip.color}" aria-hidden="true">${esc(chip.mono)}</span>` : "");
        if (quality && s.count) {
          const pct = Math.min(100, Math.round(100 * s.count.done / s.count.total));
          extra += `<span class="qbar" role="img" aria-label="${s.count.done} of ${s.count.total} criteria checked"><i style="width:${pct}%"></i></span><span class="meta">${s.count.done} / ${s.count.total}</span>`;
        }
      }
    }
    if (s.state === "skipped") extra = '<span class="meta">not needed</span>';
    const titleAttr = s.state === "skipped" ? ' title="low risk: no review"' : "";
    html += `<span class="step ${s.state === "todo" ? "" : s.state}"${titleAttr} ${liveStep ? `${TIP} data-tip="${esc(item.key)}"` : ""}><span class="n">${icon}${sent}</span><span class="lbl">${esc(s.label + (s.state === "fail" ? " · blocked" : ""))}</span>${extra}</span>`;
  });
  const curStep = steps[cur];
  const color = blocked ? "var(--st-blocked)" : curStep?.state === "wait" ? "var(--st-waiting)" : curStep?.state === "stopped" ? "var(--text-faint)" : quality ? "var(--st-qc)" : STEP_COLOR[curStep?.id] || "var(--accent)";
  return `<div class="flow" style="--c:${color}">${html}</div>`;
}

export function renderStripHtml(snap, { nowMs = Date.now() } = {}) {
  const items = snap.items;
  const tasks = items.filter(isLeaf);
  const counts = Object.fromEntries(Object.keys(STATUS_LABEL).map((c) => [c, tasks.filter((t) => t.status === c).length]));
  const piped = pipelineItems(tasks);
  const flight = [...piped, ...tasks.filter((x) => isWaiting(x) && !piped.includes(x))];
  const stopped = stoppedKeys(tasks, nowMs);
  const inFlight = flight.filter((x) => !isStopped(x, nowMs)).length;
  const pipes = flight.map((x) => {
    const n = reworkSummary(x).total;
    return `<div class="pipe" data-key="${esc(x.key)}">
      <div class="who"><span class="k mono" ${TIP} data-tip="${esc(x.key)}">${esc(x.key)}</span>${isQuality(x) ? '<span class="badge qcb">QC</span>' : ""}${isWaiting(x) ? '<span class="badge waiting">waiting</span>' : ""}${x.risk === "high" || x.risk === "medium" ? `<span class="badge ${x.risk}">${x.risk}</span>` : ""}${n ? `<span class="badge rw">↺ ${n}</span>` : ""}</div>
      ${flow(x, nowMs)}<span class="cost">${money(costOf(x))}</span></div>`;
  }).join("");
  const agents = stripChips(agentRows(tasks, nowMs)).map(({ agent, row }) => row
    ? `<span class="chip"><span class="chip-slot">${esc(agent)}</span> <b class="mono">${esc(row.key)}</b></span>`
    : '<span class="chip faint">idle</span>').join("");
  const q = snap.queue.map((e) => e.key);
  const t = snap.totals;
  const counted = tasks.filter((x) => x.status !== "cancelled");
  const pct = counted.length ? (100 * counts.done) / counted.length : 0;
  const hinfo = `
      <span class="ttl">Squad · ${inFlight} in flight</span>${stopped.length ? `<span class="stopcount">${stopped.length} stopped</span>` : ""}
      <span class="agents">${agents}</span>
      <span class="faint">queue ${q.length ? q.map(esc).join(", ") : "—"}</span>
      <span class="faint">today ${money(t.today_cost_usd)} · total ${money(t.cost_usd)}</span>
      <span class="progress"><span class="bar"><i style="width:${pct}%"></i></span><span class="txt">${counts.done} / ${counted.length} done</span></span>`;
  return { hinfo, body: pipes || '<div class="idle">Squad is idle</div>' };
}
