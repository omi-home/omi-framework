import { findingRows } from "../model/board.js";
import { SEVERITIES } from "../model/labels.js";
import { esc } from "../../shared/model/html.js";

export function renderFindings(snap, state) {
  const all = snap.findings || [];
  const rows = findingRows(all, { repo: state.frepo, severity: state.fsev });
  const sel = (id, all, values, cur) => `<select class="filter" id="${id}" aria-label="${all}"><option value="">${all}</option>${
    values.map((v) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
  const repos = [...new Set(all.map((f) => f.repo).filter(Boolean))].sort();
  const itemLink = (k) => (k ? `<span class="mono link" data-key="${esc(k)}" tabindex="0">${esc(k)}</span>` : '<span class="faint">—</span>');
  const loc = (f) => `${f.repo ? f.repo + "/" : ""}${f.file}:L${f.line_start}${f.line_end ? "-" + f.line_end : ""}`;
  const body = rows.map((f) => `<div class="hrow frow">
    <span class="mono">${esc(f.key)}</span>
    <span><span class="badge ${f.severity === "risk" ? "high" : ""}">${esc(f.severity)}</span></span>
    <span>${esc(f.status)}</span>
    <span class="mono loc">${esc(loc(f))}</span>
    <span class="ftext">${esc(f.text)}</span>
    <span>${itemLink(f.found_in)}</span><span>${itemLink(f.fixed_by)}</span></div>`).join("");
  return `<div class="vbody"><div class="dtools">${sel("fnd-repo", "All repos", repos, state.frepo)}${sel("fnd-sev", "All severities", SEVERITIES, state.fsev)}</div>
    <div class="htable"><div class="hrow frow head"><span>Key</span><span>Severity</span><span>Status</span><span>Location</span><span>Text</span><span>Found in</span><span>Planned in</span></div>
    <div class="hbody">${body || '<div class="empty">No unhandled findings</div>'}</div></div></div>`;
}
