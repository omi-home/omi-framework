import { feedbackRows, feedbackCounts, feedbackPlugins } from "../model/feedback.js";
import { esc } from "../../shared/model/html.js";
import { render as markdown } from "../../markdown/model/markdown.js";

const C = { new: "var(--st-waiting)", planned: "var(--accent)", done: "var(--st-done)", dismissed: "var(--st-cancelled)" };
const TABS = [["open", "Open"], ["new", "New"], ["planned", "Planned"], ["done", "Done"], ["dismissed", "Dismissed"]];
const KINDS = ["bug", "change", "idea"];

const kind = (r) => `<span class="badge ${r.kind === "bug" ? "high" : ""}">${esc(r.kind)}</span>`;
const stat = (r) => `<span class="fbstat" style="--c:${C[r.status] ?? "var(--text-faint)"}">${esc(r.status)}</span>`;
const fixLink = (k) => `<button class="link" title="Open the task" data-key="${esc(k)}">${esc(k)}</button>`;

function splitReport(body) {
  const text = String(body ?? "").replace(/\r\n?/g, "\n");
  const seen = [], parts = [];
  for (const block of text.split(/^(?=##\s)/m)) {
    const head = /^##\s+(.+?)\s*(?:\n|$)/.exec(block);
    if (head && head[1].toLowerCase() === "occurrences") {
      for (const line of block.slice(head[0].length).split("\n")) {
        const o = /^-\s+(\d{4}-\d{2}-\d{2})\s+(\S+)/.exec(line.trim());
        if (o) seen.push([o[1], o[2]]);
      }
    } else parts.push(block);
  }
  return { body: parts.join("").trim(), seen };
}

export function feedbackHtml(snap, state = {}) {
  const all = snap?.feedback || [];
  const status = state.fbs || "open";
  const counts = feedbackCounts(all);
  const sel = (id, label, empty, values, cur) => `<select class="filter" id="${id}" aria-label="${label}"><option value="">${empty}</option>${
    values.map((v) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
  const rows = feedbackRows(all, { status, plugin: state.fbp || null, kind: state.fbk || null, text: state.text || "" });
  const body = rows.map((r) => `<div class="hrow item fbrow" data-feedback="${esc(r.key)}" tabindex="0" role="button" aria-label="${esc(r.key)} ${esc(r.title)}">
    <span class="mono">${esc(r.key)}</span><span>${kind(r)}</span><span>${stat(r)}</span><span class="muted c-plugin">${esc(r.plugin)}</span>
    <span class="ftext">${esc(r.title)}${r.blocked ? ' <span class="badge medium">stopped work</span>' : ""}${r.reason ? ` <span class="faint">(${esc(r.reason)})</span>` : ""}</span>
    <span class="num">${esc(r.seen ?? 0)}×</span><span class="faint c-last">${esc(r.last_seen || "")}</span>
    <span>${r.fixes?.length ? fixLink(r.fixes[0]) : '<span class="faint">—</span>'}</span></div>`).join("")
    || '<div class="empty">No feedback here</div>';
  return `<div class="vbody"><div class="dtools"><div class="fbtabs" id="tabs" role="group" aria-label="Status">${
    TABS.map(([k, l]) => `<button data-t="${k}" aria-pressed="${k === status}">${l}<span class="n">${counts[k]}</span></button>`).join("")
  }</div>${sel("f-plugin", "Plugin", "All plugins", feedbackPlugins(all), state.fbp)}${sel("f-kind", "Kind", "All kinds", KINDS, state.fbk)}</div>
    <div class="htable"><div class="hrow fbrow head"><span>Key</span><span>Kind</span><span>Status</span><span class="c-plugin">Plugin</span><span>Report</span><span title="How many times it was reported">Seen</span><span class="c-last">Last seen</span><span>Fixed by</span></div>
    <div class="hbody" id="body">${body}</div></div></div>`;
}

export function feedbackPanelHtml(report) {
  const { body, seen } = splitReport(report.body);
  const fixes = report.fixes || [];
  return `
    <header><div class="k"><span class="mono">${esc(report.key)}</span>${report.former_item ? `<span class="faint">was ${esc(report.former_item)}</span>` : ""}<button class="close" id="close" aria-label="Close">✕</button></div>
      <h3>${esc(report.title)}</h3><div class="tags">${kind(report)}${stat(report)}<span class="chip-slot">${esc(report.plugin)}</span></div></header>
    <div class="scroll"><section><dl class="kv"><dt>Fixed by</dt><dd class="mono">${fixes.length ? fixes.map(fixLink).join(", ") : "—"}</dd>${report.reason ? `<dt>Reason</dt><dd>${esc(report.reason)}</dd>` : ""}</dl></section>
      <section><h4>Seen ${seen.length}×</h4><ul class="fbseen">${seen.map(([d, w]) => `<li><span class="mono">${esc(d)}</span> <span class="muted">${esc(w)}</span></li>`).join("")}</ul></section>
      <section><h4>Report</h4><div class="md">${markdown(body)}</div></section></div>`;
}
