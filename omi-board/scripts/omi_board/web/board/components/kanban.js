import { ACTIVE_STAGES, COLUMNS, columns, isStopped, money } from "../model/board.js";
import { ICON, STATUS_LABEL, STATUS_VAR } from "../model/labels.js";
import { esc } from "../../shared/model/html.js";
import { clock, costOf, kindIcon, live, pill, stoppedClock, titled } from "./fragments.js";

export function renderKanban(items, snap, state, nowMs = Date.now()) {
  const byKey = new Map(snap.items.map((x) => [x.key, x]));
  const cols = columns(items);
  const card = (c) => {
    const src = byKey.get(c.key) || c;
    const stopped = isStopped(src, nowMs);
    const active = ACTIVE_STAGES.includes(c.stage) && !stopped, parent = byKey.get(c.parent);
    const color = { in_progress: "var(--st-progress)", in_review: "var(--st-review)" }[c.status] || "var(--accent)";
    const showStage = (c.stage && c.stage !== "done" && c.stage !== "ready") || c.status === "blocked";
    return `<article class="card ${active ? "active" : ""}" style="--c:${color}" data-key="${esc(c.key)}" tabindex="0">
      <div class="top">${kindIcon(c.kind)}<span class="mono">${esc(c.key)}</span>${c.risk === "high" || c.risk === "medium" ? `<span class="badge ${c.risk}">${c.risk}</span>` : ""}</div>
      <div class="ttl">${titled(c)}</div>
      ${parent ? `<div class="parent">${ICON[parent.kind] || ICON.feature}${esc(parent.title)}</div>` : ""}
      <div class="foot">${showStage ? pill(c, c.stage_since, nowMs) : ""}
        ${c.assignee && live(c) && !stopped ? `<span class="chip-slot">${esc(c.assignee)}</span>` : ""}
        <span class="sp">${c.open_findings ? `<span class="finding" title="open findings">● ${c.open_findings}</span>` : ""}
        ${live(c) && c.stage_since ? (stopped ? `<span>${ICON.clock} ${stoppedClock(src)}</span>` : `<span data-since="${esc(c.stage_since)}">${ICON.clock} ${clock(c.stage_since)}</span>`) : ""}
        <span>${money(costOf(c))}</span></span></div></article>`;
  };
  return `<div class="board">${COLUMNS.map((col) => `
    <section class="col ${col}" style="--c:var(--st-${STATUS_VAR[col]})">
      <header><span class="d"></span>${STATUS_LABEL[col]}<span class="count">${cols[col].length}</span></header>
      <div class="cards">${cols[col].length ? cols[col].map(card).join("") : '<div class="empty">Nothing here</div>'}</div></section>`).join("")}</div>`;
}

