import { elapsed } from "../model/board.js";
import { esc } from "../../shared/model/html.js";
import { STATUS_VAR, STAGE_STATUS } from "../model/labels.js";

export function shortList(v) {
  const parts = String(v == null ? "" : v).split(/[,\s]+/).filter(Boolean);
  if (parts.length <= 2 || !parts.every((p) => /[\/.]/.test(p))) return String(v == null ? "" : v);
  return `${parts.slice(0, 2).join(", ")} +${parts.length - 2} more`;
}

export function eventText(e) {
  return e.field === "finding" ? "finding " + e.new : `${e.field === "stage" ? "" : e.field + ": "}${e.old || "–"} → ${e.new}`;
}

export function eventsHtml(events, fresh, nowMs = Date.now()) {
  const color = (e) => e.field === "finding" ? "var(--st-progress)"
    : `var(--st-${STATUS_VAR[STAGE_STATUS[e.new] || e.new] || "todo"})`;
  return events.map((e, i) => `
    <li class="${i < fresh ? "fresh" : ""}" style="--c:${color(e)}" title="${esc(e.key + " " + eventText(e))}"><span class="ic"></span>
      <span><b>${esc(e.key)}</b> ${e.field === "finding" ? "finding " + esc(shortList(e.new)) : `${esc(e.field === "stage" ? "" : e.field + ": ")}${esc(shortList(e.old || "–"))} → <b style="font-family:var(--font);font-weight:600">${esc(shortList(e.new))}</b>`}<br><span class="faint" style="font-size:12px">${esc(e.actor)}</span></span>
      <span class="when" data-ago="${esc(e.at)}">${elapsed(e.at, nowMs)}</span></li>`).join("") || '<li class="faint">No activity yet</li>';
}
