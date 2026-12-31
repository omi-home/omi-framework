import { isStopped, modelLabel, money, runCost } from "../model/board.js";
import { ICON, isLeaf } from "../model/labels.js";
import { progress, why } from "../model/progress.js";
import { esc } from "../../shared/model/html.js";
import { clock, kindIcon, pill, progressHtml, stoppedClock, tipLines, titled } from "./fragments.js";
import { docPill } from "./documents.js";
import { render as markdown } from "../../markdown/model/markdown.js";

export function diffHtml(text) {
  if (!text) return '<div class="faint">No differences.</div>';
  return `<pre class="diff">${text.split("\n").map((l) => {
    const cls = l.startsWith("+++") || l.startsWith("---") ? "meta" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "";
    return `<span class="${cls}">${esc(l)}</span>`;
  }).join("\n")}</pre>`;
}

export function itemPanelHtml(d, snap, nowMs = Date.now()) {
  const feat = !isLeaf(d);
  const item = snap?.items.find((x) => x.key === d.key) || d;
  const stopped = isStopped(item, nowMs);
  const inStage = stopped
    ? stoppedClock(item) || "—"
    : `<span data-since="${esc(item.stage_since || "")}">${clock(item.stage_since) || "—"}</span>`;
  const kv = (k, v) => `<dt>${k}</dt><dd>${v}</dd>`;
  const rows = why(item, snap?.items || []);
  const p = progress(item, snap?.items || []);
  const waits = item.waits_for || d.waits_for || [];
  const progressRows = feat
    ? kv("Progress", p.all ? progressHtml(p) : '<span class="faint">—</span>') + rows.map(([k, v]) => kv(k, esc(v))).join("")
    : waits.length
      ? kv("Depends on", esc(`waiting for ${waits.join(", ")}`))
      : kv("Depends on", `<span class="mono">${d.depends_on?.length ? d.depends_on.map(esc).join(", ") : "—"}</span>`);
  return `
    <header><div class="k">${kindIcon(d.kind)}<span class="mono">${esc(d.key)}</span>${d.parent ? `<span class="faint">in ${esc(d.parent)}</span>` : ""}
      <button class="close" id="close" aria-label="Close">${ICON.close}</button></div>
      <h3>${titled(d)}</h3>
      <div class="tags">${pill(item, item.stage_since, nowMs, feat ? tipLines(rows) : "")}${d.risk === "high" || d.risk === "medium" ? `<span class="badge ${d.risk}">${d.risk} risk</span>` : ""}${d.assignee ? `<span class="chip-slot">${esc(d.assignee)}</span>` : ""}</div></header>
    <div class="scroll">
      <section><dl class="kv">${kv("Milestone", esc(d.milestone || "—"))}${kv("Repo", `<span class="mono">${esc(d.repo || "—")}</span>`)}
        ${kv("In stage for", inStage)}${kv("Cost", money(d.totals?.cost_usd))}
        ${progressRows}
        ${d.links?.length ? kv("Links", d.links.map((l) => `<div class="mono" style="font-size:12px">${esc(l.kind)}: ${esc(l.target)}</div>`).join("")) : ""}</dl></section>
      ${d.documents?.length ? `<section><h4>Documents</h4><ul class="files">${d.documents.map((x) => `<li><span class="ktag">${esc(x.kind)}</span> <a class="mono" href="#view=docs&doc=${encodeURIComponent(x.path)}" data-doclink>${esc(x.path)}</a> <span class="faint">${esc(x.status || "not synced")}</span></li>`).join("")}</ul></section>` : ""}
      ${d.body ? `<section><h4>Description</h4><div class="muted" style="white-space:pre-wrap">${esc(d.body)}</div></section>` : ""}
      ${feat ? "" : `${d.files?.length ? `<section><h4>Files</h4><ul class="files mono">${d.files.map((f) => `<li><span class="act">${esc(f.action)}</span>${esc(f.path)}</li>`).join("")}</ul></section>` : ""}
      <section><h4>Agent runs</h4><ul class="runs">${(d.runs || []).map((r) => `<li><span class="chip-slot">${esc(r.slot || "—")}</span><span class="muted">${esc(modelLabel(r.model))}${r.effort ? " · " + esc(r.effort) : ""}</span><span>${esc(r.outcome || "")}</span><span>${runCost(r)}</span></li>`).join("") || '<li class="faint">No runs yet</li>'}</ul></section>
      ${d.findings?.length ? `<section><h4>Findings</h4><ul class="files">${d.findings.map((f) => `<li><span class="badge" style="color:var(--st-progress)">${esc(f.severity)}</span> ${esc(f.file_path || "")} — ${esc(f.summary || f.title || "")}</li>`).join("")}</ul></section>` : ""}`}
      <section><h4>History</h4><ul class="hist">${(d.history || []).slice().reverse().map((e) => `<li><span class="faint" data-ago="${esc(e.at)}">${clock(e.at)}</span><span>${esc(e.field)}: ${esc(e.old || "–")} → ${esc(e.new)} · ${esc(e.actor)}</span></li>`).join("") || '<li class="faint">—</li>'}</ul></section>
    </div>`;
}

export function docPanelHtml(d, diff, state) {
  const shown = d.version || d.latest;
  const versions = Array.from({ length: d.latest }, (_, i) => d.latest - i).map((n) =>
    `<option value="${n}" ${n === shown ? "selected" : ""}>v${n}${n === d.approved_number ? " · approved" : ""}${n === d.latest ? " · latest" : ""}</option>`).join("");
  return `
    <header><div class="k"><span class="ktag">${esc(d.kind)}</span><span class="mono faint path">${esc(d.path)}</span>
      <button class="close" id="close" aria-label="Close">${ICON.close}</button></div>
      <h3>${esc(d.title)}</h3>
      <div class="tags">${docPill(d)}${d.changed_since_approval ? '<span class="badge high">changed since approval</span>' : ""}${d.missing ? '<span class="badge high">file missing</span>' : ""}
        ${d.superseded_by ? `<a class="mono" href="#view=docs&doc=${encodeURIComponent(d.superseded_by)}">→ ${esc(d.superseded_by)}</a>` : ""}</div>
      <div class="dctl"><label>Version <select id="d-ver" aria-label="Version">${versions}</select></label>
        <label class="check"><input type="checkbox" id="d-diff" ${state.diff ? "checked" : ""} ${d.approved_number ? "" : "disabled"}> Diff vs approved</label></div></header>
    <div class="scroll"><section>${state.diff ? diffHtml(diff) : `<div class="md">${markdown(d.content)}</div>`}</section></div>`;
}
