// Filter bar for the Kanban and Hierarchy views: multi-select popovers, chips, saved filters.
// state = { filter, current, open } per view, owned by app.js. Options entries are "value" or ["value", "label"].
import { FILTER_VIEWS, deleteFilter, emptyFilter, isActive, isDirty, loadSaved, saveFilter } from "./filters.js";

const LABEL = { milestone: "Milestone", kind: "Kind", status: "Status", priority: "Priority", risk: "Risk" };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const pair = (o) => (Array.isArray(o) ? o : [o, o]);
const CHEV = '<svg class="i chev-s" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>';
const clone = (f) => JSON.parse(JSON.stringify(f));
// Saved data comes from localStorage: keep only well-formed entries, and fill missing fields on apply.
const valid = (x) => !!x && typeof x.name === "string";
function normalize(view, f) {
  const out = emptyFilter(view);
  for (const k of Object.keys(out)) {
    out[k] = Array.isArray(out[k]) ? (Array.isArray(f?.[k]) ? f[k].filter((v) => typeof v === "string") : []) : f?.[k] === true;
  }
  return out;
}
const savedList = (storage, view) => loadSaved(storage, view).filter(valid);

function dropdown(view, state, options, field) {
  const sel = state.filter[field], n = sel.length;
  const opts = (options[field] || []).map(pair);
  for (const v of sel) if (!opts.some(([ov]) => ov === v)) opts.push([v, v]); // a saved value that no longer exists stays removable
  return `<div class="dd ${state.open === field ? "open" : ""}">
    <button type="button" class="ctl ${n ? "on" : ""}" data-open="${field}" aria-expanded="${state.open === field}">${LABEL[field]}${n ? ` <span class="n">${n}</span>` : ""}${CHEV}</button>
    <div class="pop">${opts.map(([v, l]) => `<label class="opt"><input type="checkbox" data-f="${field}" value="${esc(v)}" ${sel.includes(v) ? "checked" : ""}>${esc(l)}</label>`).join("") || '<div class="hint">No options.</div>'}</div>
  </div>`;
}

function savedDropdown(view, state, storage) {
  const list = savedList(storage, view), current = state.current, dirty = isDirty(list, current, state.filter), on = isActive(state.filter);
  return `<div class="dd ${state.open === "saved" ? "open" : ""}">
    <button type="button" class="ctl" data-open="saved" aria-expanded="${state.open === "saved"}"><svg class="i" viewBox="0 0 24 24"><path d="M6 3h12v18l-6-4-6 4z"/></svg>${current ? esc(current) + (dirty ? " •" : "") : "Saved filters"}${CHEV}</button>
    <div class="pop right">
      ${list.length ? list.map((s) => `<div class="opt ${s.name === current ? "cur" : ""}" data-apply="${esc(s.name)}">${esc(s.name)}<button type="button" class="x" data-del="${esc(s.name)}" title="Delete" aria-label="Delete ${esc(s.name)}">✕</button></div>`).join("") : '<div class="hint">No saved filters yet.</div>'}
      <hr>
      ${dirty ? `<div class="opt" data-update="1">Update "${esc(current)}"</div>` : ""}
      <div class="hint">Save current filters</div>
      <form class="saveform"><input id="savename" placeholder="Name" autocomplete="off" aria-label="Filter name" ${on ? "" : "disabled"}><button class="btn" ${on ? "" : "disabled"}>Save</button></form>
    </div>
  </div>`;
}

// `options.storage` (localStorage) is read for the saved-filters list.
export function filterBarHtml(view, state, options, shown, total) {
  const cfg = FILTER_VIEWS[view], f = state.filter, chips = [];
  for (const field of cfg.fields) {
    const labels = new Map((options[field] || []).map(pair));
    for (const v of f[field]) chips.push(`<span class="fchip">${LABEL[field]}: <b>${esc(labels.get(v) ?? v)}</b><button type="button" data-rm="${field}|${esc(v)}" aria-label="Remove ${esc(v)}">✕</button></span>`);
  }
  return `<div class="fbar">
      ${cfg.fields.map((field) => dropdown(view, state, options, field)).join("")}
      ${cfg.hideDone ? `<label class="toggle"><input type="checkbox" id="hidedone" ${f.hideDone ? "checked" : ""}>Hide done</label>` : ""}
      ${isActive(f) ? '<button type="button" class="clear" id="clear">Clear</button>' : ""}
      <span class="sp"></span><span class="count">${shown} / ${total} items</span>
      ${savedDropdown(view, state, options.storage)}
    </div>${chips.length ? `<div class="chips">${chips.join("")}</div>` : ""}`;
}

// Returns true when it changed `state` and the view must re-render.
export function onFilterEvent(e, view, state, storage) {
  const t = e.target;
  if (e.type === "keydown") {
    if (e.key === "Escape" && state.open) { state.open = null; return true; }
    return false;
  }
  if (!t?.closest) return false;
  if (e.type === "click") {
    const op = t.closest("[data-open]");
    if (op) { state.open = state.open === op.dataset.open ? null : op.dataset.open; return true; }
    const rm = t.closest("[data-rm]");
    if (rm) {
      const s = rm.dataset.rm, i = s.indexOf("|"), field = s.slice(0, i), v = s.slice(i + 1);
      state.filter[field] = state.filter[field].filter((x) => x !== v);
      return true;
    }
    if (t.closest("#clear")) { state.filter = emptyFilter(view); state.current = null; return true; }
    const del = t.closest("[data-del]");
    if (del) {
      deleteFilter(storage, view, del.dataset.del);
      if (state.current === del.dataset.del) state.current = null;
      return true;
    }
    const ap = t.closest("[data-apply]");
    if (ap) {
      const s = savedList(storage, view).find((x) => x.name === ap.dataset.apply);
      if (!s) return false;
      state.current = s.name; state.filter = normalize(view, s.filter); state.open = null;
      return true;
    }
    if (t.closest("[data-update]") && state.current) { saveFilter(storage, view, state.current, clone(state.filter)); state.open = null; return true; }
    if (state.open && !t.closest(".dd")) { state.open = null; return true; }
    return false;
  }
  if (e.type === "change") {
    if (t.dataset?.f) {
      const field = t.dataset.f;
      state.filter[field] = t.checked ? [...state.filter[field], t.value] : state.filter[field].filter((x) => x !== t.value);
      return true;
    }
    if (t.id === "hidedone") { state.filter.hideDone = t.checked; return true; }
    return false;
  }
  if (e.type === "submit" && t.closest(".saveform")) {
    e.preventDefault();
    const name = (t.querySelector("#savename")?.value || "").trim();
    if (!name || !isActive(state.filter)) return false;
    saveFilter(storage, view, name, clone(state.filter));
    state.current = name; state.open = null;
    return true;
  }
  return false;
}
