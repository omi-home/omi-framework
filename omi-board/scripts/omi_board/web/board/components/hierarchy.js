import { containerDone, isGroup, money } from "../model/board.js";
import { ICON, isLeaf } from "../model/labels.js";
import { progress, why } from "../model/progress.js";
import { esc } from "../../shared/model/html.js";
import { costOf, kindIcon, live, pill, progressHtml, tipLines, titled } from "./fragments.js";

export const NO_EPIC = "~no-epic";

export function leavesUnder(key, kids) {
  const out = [];
  for (const c of kids.get(key) || []) (isLeaf(c) ? out.push(c) : out.push(...leavesUnder(c.key, kids)));
  return out;
}
function costUnder(x, kids) {
  let sum = isGroup(x) && x.status !== "cancelled" ? costOf(x) : 0;
  for (const c of kids.get(x.key) || []) {
    if (isLeaf(c)) sum += c.status !== "cancelled" ? costOf(c) : 0;
    else sum += costUnder(c, kids);
  }
  return sum;
}
// Epics first, each with its FR/NFR/CR items and their tasks; everything without an epic under "No epic".
export function renderHierarchy(items, snap, collapsed) {
  const choice = collapsed.choice;
  const shown = collapsed.shown;
  const head = `<div class="hrow head"><span></span><span>Key</span><span>Title</span><span>Status</span><span>Risk</span><span>Slot</span><span>Milestone</span><span style="text-align:right">Cost</span></div>`;
  let rows = "";
  const keys = new Set(items.map((x) => x.key)), kids = new Map(), allKids = new Map();
  for (const x of items) if (x.parent && keys.has(x.parent)) kids.set(x.parent, [...(kids.get(x.parent) || []), x]);
  for (const x of snap.items) if (x.parent) allKids.set(x.parent, [...(allKids.get(x.parent) || []), x]);
  const leaf = (c, depth) => `<div class="hrow item ${depth ? `child d${depth}` : ""}" data-key="${esc(c.key)}">
    <span></span><span class="mono muted">${esc(c.key)}</span>
    <span class="title">${kindIcon(c.kind)}<span class="t">${titled(c)}</span></span>
    <span>${pill(c)}</span>
    <span>${c.risk === "high" || c.risk === "medium" ? `<span class="badge ${c.risk}">${c.risk}</span>` : '<span class="faint">low</span>'}</span>
    <span>${c.assignee && live(c) ? `<span class="chip-slot">${esc(c.assignee)}</span>` : ""}</span>
    <span class="muted">${esc(c.milestone || "")}</span><span class="num">${money(costOf(c))}</span></div>`;
  const fold = (k, done) => { const v = choice.has(k) ? choice.get(k) : done(); shown.set(k, v); return v; };
  const container = (f, depth) => {
    const p = progress(f, snap.items);
    const folded = fold(f.key, () => containerDone(f));
    let html = `<div class="hrow feature item ${f.kind} ${depth ? `child d${depth}` : ""} ${folded ? "collapsed" : ""}" data-key="${esc(f.key)}">
      <button class="chev" data-toggle="${esc(f.key)}" aria-label="Collapse">${ICON.chev}</button>
      <span class="mono muted">${esc(f.key)}</span>
      <span class="title">${kindIcon(f.kind)}<span class="t">${titled(f)}</span></span>
      <span>${pill(f, undefined, undefined, tipLines(why(f, snap.items)))}</span>
      ${p.all ? progressHtml(p) : "<span></span><span></span>"}
      <span class="muted">${f.milestone ? `${ICON.flag} ${esc(f.milestone)}` : ""}</span>
      <span class="num">${money(costUnder(f, allKids))}</span></div>`;
    if (!folded) for (const c of kids.get(f.key) || []) html += node(c, depth + 1);
    return html;
  };
  const node = (x, depth) => (isLeaf(x) ? leaf(x, depth) : container(x, depth));
  const roots = items.filter((x) => !(x.parent && keys.has(x.parent)));
  for (const e of roots.filter((x) => x.kind === "epic")) rows += node(e, 0);
  const rest = roots.filter((x) => x.kind !== "epic");
  if (rest.length) {
    const open = !fold(NO_EPIC, () => rest.every((x) => isLeaf(x) ? x.status === "done" : containerDone(x)));
    rows += `<div class="hrow group ${open ? "" : "collapsed"}"><button class="chev" data-toggle="${NO_EPIC}" aria-label="Collapse">${ICON.chev}</button>
      <span></span><span class="title"><span class="t">No epic</span></span><span class="faint">${rest.length} items</span></div>`;
    if (open) for (const x of rest) rows += node(x, 1);
  }
  return `<div class="htable">${head}<div class="hbody">${rows || '<div class="empty">No items match the filters.</div>'}</div></div>`;
}
