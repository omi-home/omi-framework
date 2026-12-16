import { elapsed } from "../model/board.js";
import { esc } from "../../shared/model/html.js";
import { KIND_TAG, STATUS_LABEL, STATUS_VAR, STAGE_STATUS } from "../model/labels.js";
import { CHEVRON } from "./strip.js";

function clockAt(iso, nowMs) {
  return elapsed(iso, nowMs);
}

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
      <span class="when" data-ago="${esc(e.at)}">${clockAt(e.at, nowMs)}</span></li>`).join("") || '<li class="faint">No activity yet</li>';
}

export function filterOptionsHtml(view, snap) {
  const kinds = view === "hierarchy" ? Object.keys(KIND_TAG) : ["task", "bug", "chore"];
  return {
    milestone: (snap.milestones || []).map((m) => m.name),
    kind: kinds.map((k) => [k, KIND_TAG[k]]),
    status: ["todo", "in_progress", "in_review", "blocked", "done", "cancelled"].map((s) => [s, STATUS_LABEL[s]]),
    priority: ["p0", "p1", "p2", "p3"], risk: ["high", "medium", "low"],
  };
}

export function repoOptionsHtml(items, current) {
  const uniq = (f) => [...new Set(items.map(f).filter(Boolean))].sort();
  const values = uniq((x) => x.repo);
  return `<option value="">All repos</option>` +
    values.map((v) => `<option ${v === current ? "selected" : ""} value="${esc(v)}">${esc(v)}</option>`).join("");
}

export function stripShellHtml() {
  return `<div class="ph"><button class="tog" id="squad-tog" aria-controls="squad-body">${CHEVRON}</button><span class="hinfo"></span></div><div class="body" id="squad-body"></div>`;
}
