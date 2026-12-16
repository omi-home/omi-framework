import { esc } from "../../shared/model/html.js";
import { clock } from "./fragments.js";
import { DOC_KIND, DOC_STATUS } from "../model/labels.js";

export const docPill = (d) => `<span class="pill dstat-${esc(d.status)}"><span class="d"></span>${esc(d.status)}</span>`;
export function renderDocs(snap, state) {
  const docs = snap.documents.filter((d) => (!state.dkind || d.kind === state.dkind) && (!state.dstatus || d.status === state.dstatus));
  const sel = (id, all, values, cur) => `<select class="filter" id="${id}" aria-label="${all}"><option value="">${all}</option>${
    values.map((v) => `<option value="${v}" ${v === cur ? "selected" : ""}>${v}</option>`).join("")}</select>`;
  const rows = docs.map((d) => `<div class="drow item ${d.path === state.doc ? "sel" : ""}" data-doc="${esc(d.path)}" tabindex="0">
    <span><span class="ktag">${esc(d.kind)}</span></span><span class="title">${esc(d.title)}<span class="faint mono path">${esc(d.path)}</span></span>
    <span>${docPill(d)}</span>
    <span>${d.changed_since_approval ? '<span class="badge high">changed</span>' : ""}${d.missing ? '<span class="badge high">missing</span>' : ""}</span>
    <span class="num">${d.latest}</span><span class="muted" data-ago="${esc(d.updated_at)}">${clock(d.updated_at)}</span></div>`).join("");
  return `<div class="vbody"><div class="dtools">${sel("d-kind", "All kinds", DOC_KIND, state.dkind)}${sel("d-status", "All statuses", DOC_STATUS, state.dstatus)}</div>
    <div class="dtable"><div class="drow head"><span>Kind</span><span>Title</span><span>Status</span><span>Changed</span><span>Versions</span><span>Updated</span></div>
    <div class="dbody">${rows || '<div class="empty">No documents. Run <span class="mono">doc sync</span>.</div>'}</div></div></div>`;
}
