import { flowSteps, harnessChip, stepTip } from "../model/board.js";
import { esc } from "../../shared/model/html.js";

export function tipHtml(snap, el, nowMs = Date.now()) {
  const item = snap?.items.find((x) => x.key === el.dataset.tip);
  if (!item) return null;
  const steps = flowSteps(item, nowMs);
  const step = steps.find((s) => ["now", "fail", "wait", "stopped"].includes(s.state)) || steps[0];
  const t = stepTip(item, step, nowMs);
  const chip = step.harness ? harnessChip(step.harness) : null;
  const rows = t.rows.map(([k, v]) => {
    const val = k === "Harness" && chip ? `<span class="hn" style="--hc:${chip.color}"><b>${esc(chip.mono)}</b>${esc(v)}</span>` : esc(v);
    return `<dt>${esc(k)}</dt><dd>${val}</dd>`;
  }).join("");
  return `<h4>${esc(t.heading)}</h4><div class="tt">${esc(t.title)}</div><dl>${rows}</dl>${t.rework ? `<div class="rwl">↺ rework · ${esc(t.rework)}</div>` : ""}`;
}
