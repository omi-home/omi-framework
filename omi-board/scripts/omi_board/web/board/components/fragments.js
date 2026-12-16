import { ACTIVE_STAGES, elapsed, isWaiting, waitingLabel } from "../model/board.js";
import { ICON, KIND_TAG, STATUS_LABEL, isLeaf } from "../model/labels.js";
import { esc } from "../../shared/model/html.js";

export const clock = (iso) => elapsed(iso, Date.now());
export const costOf = (x) => x.cost_usd || 0;
export const kindIcon = (k) => `<span class="kind ${k}" title="${esc(k)}">${ICON[k] || ICON.task}</span>`;
export const tag = (k) => `<span class="ktag ${esc(k)}">${esc(KIND_TAG[k] || k)}</span>`;
export const titled = (x) => `${tag(x.kind)}${esc(x.title)}`;
export function pill(x, since = x.stage_since) {
  if (isWaiting(x)) {
    return `<span class="pill s-waiting"><span class="d"></span>${waitingLabel({ ...x, stage_since: null })}${since ? ` · <span data-since="${esc(since)}">${clock(since)}</span>` : ""}</span>`;
  }
  const label = STATUS_LABEL[x.status] + (x.stage && x.stage !== "done" && x.stage !== "ready" ? " · " + x.stage : "");
  return `<span class="pill s-${x.status} ${ACTIVE_STAGES.includes(x.stage) ? "active" : ""}"><span class="d"></span>${esc(label)}</span>`;
}
export const live = (x) => ACTIVE_STAGES.includes(x.stage) || x.status === "blocked";
export const bar = (pct) => `<i data-w="${pct}" style="width:0"></i>`;
