import { ACTIVE_STAGES, elapsed, isStopped, isWaiting, waitingLabel } from "../model/board.js";
import { isQuality, qualityCount } from "../model/quality_flow.js";
import { ICON, KIND_TAG, STATUS_LABEL, shownStatus } from "../model/labels.js";
import { esc } from "../../shared/model/html.js";

export const clock = (iso) => elapsed(iso, Date.now());
export const stoppedClock = (item) => elapsed(item.stage_since, Date.parse(item.live.at));
export const costOf = (x) => x.cost_usd || 0;
export const kindIcon = (k) => `<span class="kind ${k}" title="${esc(k)}">${ICON[k] || ICON.task}</span>`;
export const tag = (k) => `<span class="ktag ${esc(k)}">${esc(KIND_TAG[k] || k)}</span>`;
export const titled = (x) => `${tag(x.kind)}${esc(x.title)}`;
export const tipLines = (rows) => rows.map(([k, v]) => `${k}: ${v}`).join(" · ");
export function pill(x, since = x.stage_since, nowMs = Date.now(), tip = "") {
  const title = tip ? ` title="${esc(tip)}"` : "";
  if (isWaiting(x)) {
    return `<span class="pill s-waiting"${title}><span class="d"></span>${waitingLabel({ ...x, stage_since: null })}${since ? ` · <span data-since="${esc(since)}">${clock(since)}</span>` : ""}</span>`;
  }
  if (isQuality(x) && x.status !== "blocked" && ACTIVE_STAGES.includes(x.stage)) {
    const count = qualityCount(x);
    const stopped = isStopped(x, nowMs);
    const label = "In QC" + (count ? ` · ${count.done} / ${count.total}` : "") + (stopped ? " · stopped" : "");
    return `<span class="pill s-in_qc ${ACTIVE_STAGES.includes(x.stage) && !stopped ? "active" : ""}"${title}><span class="d"></span>${esc(label)}</span>`;
  }
  const shown = shownStatus(x);
  const label = STATUS_LABEL[shown] + (x.stage && x.stage !== "done" && x.stage !== "ready" ? " · " + x.stage : "");
  const stopped = isStopped(x, nowMs);
  return `<span class="pill s-${shown === "waiting" ? "dep" : shown} ${ACTIVE_STAGES.includes(x.stage) && !stopped ? "active" : ""}"${title}><span class="d"></span>${esc(label)}${stopped ? esc(" · stopped") : ""}</span>`;
}
export const live = (x) => ACTIVE_STAGES.includes(x.stage) || x.status === "blocked";

const STEP_WORDS = { "": "to come", now: "running", ok: "finished" };
const QC_WORDS = { "": "to come", now: "running", ok: "passed" };

export function progressHtml({ done, part = 0, all, review = null, qc = null }) {
  const seg = (v, name) => v === null ? "" : `<span class="pseg pstep" style="--c:${name === "QC" ? "var(--st-qc)" : "var(--st-review)"}" title="${esc(`${name}: ${STEP_WORDS[v]}`)}">${v === "ok" ? '<i class="pfull" style="width:100%"></i>' : v === "now" ? '<i class="pnow"></i>' : ""}</span>`;
  const words = `${done} of ${all} tasks done${part ? `, ${part} in progress` : ""}${review === null ? "" : `; plan review ${STEP_WORDS[review]}; quality control ${QC_WORDS[qc]}`}`;
  return `<span class="pbar" role="img" aria-label="${esc(words)}" title="${esc(words)}"><span class="ptrack"><span class="pseg pkids"><i class="pfull" style="width:${100 * done / all}%"></i><i class="ppart" style="width:${100 * part / all}%"></i></span>${seg(review, "Plan review")}${seg(qc, "QC")}</span><span class="ptxt">${done}/${all}</span></span>`;
}
