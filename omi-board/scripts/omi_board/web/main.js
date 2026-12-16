import { ACTIVE_STAGES, COLUMNS, diffSnapshots, elapsed, exactKey, filterItems, findingCounts, isClosed, isWaiting, railTab as pickRailTab, money, containerDone } from "./board/model/board.js";
import { ICON, KIND_TAG, STATUS_LABEL, STATUS_VAR, STAGE_STATUS, isLeaf } from "./board/model/labels.js";
import { render as markdown } from "./markdown/model/markdown.js";
import { FILTER_VIEWS, emptyFilter } from "./filters/model/filters.js";
import { filterBarHtml, onFilterEvent } from "./filters/components/filter_bar.js";
import { showSettings, historyList } from "./settings.js";
import { showQuota } from "./quota.js";
import { esc } from "./shared/model/html.js";
import { fetchDoc, fetchDocDiff, fetchItem, connectEvents } from "./board/api/board_api.js";
import { renderHierarchy, leavesUnder } from "./board/components/hierarchy.js";
import { renderKanban } from "./board/components/kanban.js";
import { renderDocs } from "./board/components/documents.js";
import { renderFindings } from "./board/components/findings.js";
import { itemPanelHtml, docPanelHtml, diffHtml, progressText } from "./board/components/panel.js";
import { chromeHtml } from "./board/components/chrome.js";
import { renderStripHtml, CHEVRON, TIP } from "./board/components/strip.js";
import { tipHtml } from "./board/components/tooltip.js";
import { clock, costOf } from "./board/components/fragments.js";

const $ = (s, el = document) => el.querySelector(s);
const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

let snap = null;
let flash = new Set();
const choice = new Map();
const shown = new Map();
let openKey = null;
let docOpen = false;
const NO_EPIC = "~no-epic";

function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  const view = ["hierarchy", "docs", "findings", "settings"].includes(p.get("view")) ? p.get("view") : "kanban";
  return { view, doc: p.get("doc") || null, ver: p.get("ver") || null, diff: p.get("diff") === "1",
    dkind: p.get("dkind") || null, dstatus: p.get("dstatus") || null, frepo: p.get("frepo") || null, fsev: p.get("fsev") || null,
    repo: p.get("repo") || null, text: p.get("q") || "" };
}
function writeHash(s) {
  const p = new URLSearchParams();
  if (s.view !== "kanban") p.set("view", s.view);
  for (const [k, v] of [["repo", s.repo], ["q", s.text]]) if (v) p.set(k, v);
  if (s.view === "findings") {
    for (const [k, v] of [["frepo", s.frepo], ["fsev", s.fsev]]) if (v) p.set(k, v);
  }
  if (s.view === "docs") {
    for (const [k, v] of [["doc", s.doc], ["ver", s.ver], ["dkind", s.dkind], ["dstatus", s.dstatus]]) if (v) p.set(k, v);
    if (s.diff) p.set("diff", "1");
  }
  const h = p.toString();
  history.replaceState(null, "", h ? `#${h}` : location.pathname + location.search);
}
let state = readHash();
const railSaved = () => { try { return localStorage.getItem("omi-board.rail"); } catch { return null; } };
let railTab = pickRailTab(railSaved());
function setRailTab(t) {
  railTab = pickRailTab(t);
  try { localStorage.setItem("omi-board.rail", railTab); } catch {}
  render();
  showQuota($("#quota")).then((data) => {
    if (data && histShown()) $("#rail-hist").innerHTML = historyList(data.history, Date.now());
  });
}
const histShown = () => railTab === "history" && state.view !== "settings";
const fstate = Object.fromEntries(Object.keys(FILTER_VIEWS).map((v) => [v, { filter: emptyFilter(v), current: null, open: null }]));
function setState(patch) {
  if (patch.view) for (const v in fstate) fstate[v].open = null;
  state = { ...state, ...patch };
  writeHash(state);
  render();
}

function chrome() {
  document.body.innerHTML = chromeHtml(state);
  $("#q").value = state.text;
  setCollapsed(localStorage.getItem("omi-board.sidebar") === "collapsed");
}
function setCollapsed(c) {
  $("#shell").classList.toggle("collapsed", c);
  $("#toggle").setAttribute("aria-expanded", String(!c));
  localStorage.setItem("omi-board.sidebar", c ? "collapsed" : "open");
}

function fillFilters(items) {
  const opts = (id, all, values, cur, label = (v) => v) => {
    const el = $(id);
    el.innerHTML = `<option value="">${all}</option>` +
      values.map((v) => `<option ${v === cur ? "selected" : ""} value="${esc(v)}">${esc(label(v))}</option>`).join("");
  };
  const uniq = (f) => [...new Set(items.map(f).filter(Boolean))].sort();
  opts("#f-repo", "All repos", uniq((x) => x.repo), state.repo);
}

const squadClosed = () => localStorage.getItem("omi-board.squad") === "closed";
function renderStrip() {
  const a = document.activeElement;
  const was = a && $("#strip").contains(a) ? { id: a.id, tip: a.dataset?.tip, key: a.classList?.contains("k") } : null;
  const tipOn = tipEl()?.classList.contains("on");
  const { hinfo, body } = renderStripHtml(snap, { nowMs: Date.now(), closed: squadClosed() });
  const closed = squadClosed();
  const strip = $("#strip");
  strip.classList.toggle("closed", closed);
  const first = !$("#squad-tog");
  if (first) {
    strip.innerHTML = `<div class="ph"><button class="tog" id="squad-tog" aria-controls="squad-body">${CHEVRON}</button><span class="hinfo"></span></div><div class="body" id="squad-body"></div>`;
  }
  const tog = $("#squad-tog"), bodyEl = $("#squad-body");
  tog.setAttribute("aria-expanded", String(!closed));
  tog.title = `${closed ? "Show" : "Hide"} pipelines (\`)`;
  bodyEl.inert = closed;
  if (first || !closed) bodyEl.hidden = closed;
  strip.querySelector(".hinfo").innerHTML = hinfo;
  bodyEl.innerHTML = body;
  if (was && !was.id) {
    const el = [...strip.querySelectorAll("[data-tip]")].find((n) => n.dataset.tip === was.tip && n.classList.contains("k") === was.key);
    if (el) { el.focus(); if (tipOn) showTip(el); else hideTip(); } else hideTip();
  } else if (!was || was.id) hideTip();
}
let squadEnd;
function toggleSquad() {
  const closed = !squadClosed();
  localStorage.setItem("omi-board.squad", closed ? "closed" : "open");
  const strip = $("#strip"), tog = $("#squad-tog"), body = $("#squad-body");
  if (closed) strip.classList.add("closed");
  tog.setAttribute("aria-expanded", String(!closed));
  tog.title = `${closed ? "Show" : "Hide"} pipelines (\`)`;
  body.removeEventListener("transitionend", squadEnd);
  if (!closed) {
    body.hidden = false; body.inert = false; void body.offsetHeight;
    strip.classList.remove("closed");
    return;
  }
  body.inert = true;
  squadEnd = (e) => { if (e.propertyName === "max-height") { body.hidden = true; body.removeEventListener("transitionend", squadEnd); } };
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) body.hidden = true;
  else body.addEventListener("transitionend", squadEnd);
}

const tipEl = () => $("#tip");
function hideTip() { tipEl()?.classList.remove("on"); }
function showTip(el) {
  const html = tipHtml(snap, el);
  if (!html) return hideTip();
  const tip = tipEl();
  tip.innerHTML = html;
  tip.classList.add("on");
  const r = el.getBoundingClientRect(), b = tip.getBoundingClientRect();
  tip.style.left = Math.min(Math.max(8, r.left + r.width / 2 - b.width / 2), innerWidth - b.width - 8) + "px";
  tip.style.top = (r.top - b.height - 8 >= 8 ? r.top - b.height - 8 : r.bottom + 8) + "px";
}
const onTipEvent = (e) => { const el = e.target.closest?.("[data-tip]"); el ? showTip(el) : hideTip(); };
document.addEventListener("mouseover", onTipEvent);
document.addEventListener("focusin", onTipEvent);
document.addEventListener("focusout", hideTip);

function shortList(v) {
  const parts = String(v == null ? "" : v).split(/[,\s]+/).filter(Boolean);
  if (parts.length <= 2 || !parts.every((p) => /[\/.]/.test(p))) return String(v == null ? "" : v);
  return `${parts.slice(0, 2).join(", ")} +${parts.length - 2} more`;
}
function eventText(e) {
  return e.field === "finding" ? "finding " + e.new : `${e.field === "stage" ? "" : e.field + ": "}${e.old || "–"} → ${e.new}`;
}
function renderEvents(fresh) {
  const color = (e) => e.field === "finding" ? "var(--st-progress)"
    : `var(--st-${STATUS_VAR[STAGE_STATUS[e.new] || e.new] || "todo"})`;
  $("#events").innerHTML = snap.events.map((e, i) => `
    <li class="${i < fresh ? "fresh" : ""}" style="--c:${color(e)}" title="${esc(e.key + " " + eventText(e))}"><span class="ic"></span>
      <span><b>${esc(e.key)}</b> ${e.field === "finding" ? "finding " + esc(shortList(e.new)) : `${esc(e.field === "stage" ? "" : e.field + ": ")}${esc(shortList(e.old || "–"))} → <b style="font-family:var(--font);font-weight:600">${esc(shortList(e.new))}</b>`}<br><span class="faint" style="font-size:12px">${esc(e.actor)}</span></span>
      <span class="when" data-ago="${esc(e.at)}">${clock(e.at)}</span></li>`).join("") || '<li class="faint">No activity yet</li>';
}

function filterOptions(view) {
  const kinds = view === "hierarchy" ? Object.keys(KIND_TAG) : ["task", "bug", "chore"];
  return {
    milestone: (snap.milestones || []).map((m) => m.name),
    kind: kinds.map((k) => [k, KIND_TAG[k]]),
    status: ["todo", "in_progress", "in_review", "blocked", "done", "cancelled"].map((s) => [s, STATUS_LABEL[s]]),
    priority: ["p0", "p1", "p2", "p3"], risk: ["high", "medium", "low"],
    storage: localStorage,
  };
}
function paint(view, body, shown, total) {
  const c = $("#content"), bar = $("#fbar");
  if (document.activeElement?.id === "savename" && bar?.dataset.view === view && $("#vbody")) {
    $(".count", bar).textContent = `${shown} / ${total} items`;
    $("#vbody").innerHTML = body;
    return;
  }
  c.innerHTML = `<div id="fbar" data-view="${view}">${filterBarHtml(view, fstate[view], filterOptions(view), shown, total)}</div><div class="vbody" id="vbody">${body}</div>`;
}

async function refreshDoc() {
  const path = state.doc;
  if (!path || state.view !== "docs") { if (docOpen) closePanel(); return; }
  docOpen = true;
  document.body.classList.add("open");
  let d, diff = "";
  try {
    d = await fetchDoc(path, state.ver);
    if (state.diff) diff = (await fetchDocDiff(path)).diff;
  } catch {
    if (state.doc === path) $("#panel").innerHTML = `<div class="scroll"><section>Could not load ${esc(path)}</section></div>`;
    return;
  }
  if (state.doc !== path) return;
  $("#panel").innerHTML = docPanelHtml(d, diff, state);
}

async function openPanel(key) {
  openKey = key;
  docOpen = false;
  document.body.classList.add("open");
  await refreshPanel();
  $("#close")?.focus();
}
function closePanel() {
  openKey = null;
  if (docOpen) { docOpen = false; if (state.doc) setState({ doc: null, ver: null, diff: false }); }
  document.body.classList.remove("open");
}
async function refreshPanel() {
  if (!openKey) return;
  const key = openKey;
  let d;
  try {
    d = await fetchItem(key);
  } catch {
    if (openKey === key) $("#panel").innerHTML = `<div class="scroll"><section>Could not load ${esc(key)}</section></div>`;
    return;
  }
  if (openKey !== key) return;
  $("#panel").innerHTML = itemPanelHtml(d, snap);
}

function render() {
  if (!snap) return;
  const reduce = reduceMotion();
  document.body.classList.toggle("v-docs", state.view === "docs" || state.view === "findings" || state.view === "settings");
  document.body.classList.toggle("v-settings", state.view === "settings");
  for (const [id, t] of [["quota", "quota"], ["rail-act", "activity"], ["rail-hist", "history"]]) $("#" + id).hidden = railTab !== t;
  for (const b of document.querySelectorAll("[data-rtab]")) {
    const on = b.dataset.rtab === railTab;
    b.setAttribute("aria-selected", String(on));
    b.tabIndex = on ? 0 : -1;
  }
  const n = findingCounts(snap.findings || []).open;
  $("#findings-count").textContent = n || "";
  $("#content").classList.toggle("pinned", state.view in FILTER_VIEWS || state.view === "docs" || state.view === "findings");
  const items = filterItems(snap.items, { repo: state.repo, text: state.text, filter: fstate[state.view]?.filter ?? null });
  const prevCards = [...document.querySelectorAll("#content .card[data-key]")];
  const before = new Map([...document.querySelectorAll("#content [data-key]")].map((el) => [el.dataset.key, el.getBoundingClientRect()]));
  const status = new Map(snap.items.map((x) => [x.key, x.status]));
  const ghosts = state.view === "kanban" && !reduce
    ? prevCards.filter((el) => status.get(el.dataset.key) === "done").map((el) => {
      const r = el.getBoundingClientRect(), g = el.cloneNode(true);
      g.classList.add("leaving");
      Object.assign(g.style, { position: "fixed", left: r.left + "px", top: r.top + "px", width: r.width + "px", margin: 0, zIndex: 5 });
      return g;
    }) : [];
  $("#project").textContent = snap.project ? `/ ${snap.project}` : "";
  for (const t of document.querySelectorAll(".tab")) (t.dataset.view === state.view ? t.setAttribute("aria-current", "page") : t.removeAttribute("aria-current"));
  fillFilters(snap.items);
  if (state.view === "kanban") {
    const body = renderKanban(items, snap);
    const cols = Object.fromEntries(COLUMNS.map((c) => [c, items.filter((x) => x.kind === "task" || x.kind === "bug" || x.kind === "chore").filter((x) => x.status === c)]));
    const shownN = COLUMNS.reduce((a, c) => a + cols[c].length, 0);
    const totalN = snap.items.filter((x) => isLeaf(x) && x.status !== "done" && x.status !== "cancelled").length;
    paint("kanban", body, shownN, totalN);
  } else if (state.view === "hierarchy") {
    paint("hierarchy", renderHierarchy(items, snap, { choice, shown }), items.length, snap.items.length);
  } else if (state.view === "docs") {
    $("#content").innerHTML = renderDocs(snap, state);
  } else if (state.view === "findings") {
    $("#content").innerHTML = renderFindings(snap, state);
  } else if (state.view === "settings") {
    showSettings($("#content"), false);
  }
  if (state.view === "docs") { if (state.doc) refreshDoc(); else if (docOpen) closePanel(); }
  else if (docOpen) closePanel();
  renderStrip();
  for (const el of document.querySelectorAll("#content [data-key]")) {
    const old = before.get(el.dataset.key);
    if (!reduce && old) {
      const r = el.getBoundingClientRect(), dx = old.left - r.left, dy = old.top - r.top;
      if (dx || dy) el.animate([{ transform: `translate(${dx}px,${dy}px)` }, { transform: "none" }], { duration: 520, easing: "cubic-bezier(.2,.7,.2,1)" });
    }
    if (flash.has(el.dataset.key)) el.classList.add("flash");
  }
  for (const g of ghosts) {
    document.body.appendChild(g);
    g.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateX(40px) scale(.96)" }], { duration: 700, easing: "ease-in", fill: "forwards" })
      .finished.then(() => g.remove(), () => g.remove());
  }
  requestAnimationFrame(() => {
    for (const i of document.querySelectorAll("i[data-w]")) i.style.width = i.dataset.w + "%";
  });
}

function onBoard(next) {
  const d = diffSnapshots(snap, next);
  flash = new Set([...d.added, ...d.moved, ...d.changed]);
  const known = snap ? new Set(snap.events.map((e) => `${e.key}|${e.at}|${e.field}|${e.new}`)) : null;
  const fresh = known ? next.events.filter((e) => !known.has(`${e.key}|${e.at}|${e.field}|${e.new}`)).length : 0;
  snap = next;
  render();
  if (state.view === "settings") showSettings($("#content"), true);
  renderEvents(fresh);
  showQuota($("#quota")).then((data) => {
    if (data && histShown()) $("#rail-hist").innerHTML = historyList(data.history, Date.now());
  });
  if (openKey) refreshPanel();
}
function connect() {
  connectEvents(onBoard, (on) => {
    $("#live").classList.toggle("off", !on);
    $("#liveTxt").textContent = on ? "Live" : "Offline";
  });
}

function tickClocks() {
  for (const el of document.querySelectorAll("[data-since]")) {
    const t = clock(el.dataset.since);
    if (el.lastChild) el.lastChild.textContent = el.children.length ? " " + t : t;
  }
  for (const el of document.querySelectorAll("[data-ago]")) el.textContent = clock(el.dataset.ago);
}

chrome();
$("#f-repo").addEventListener("change", (e) => setState({ repo: e.target.value || null }));
$("#q").addEventListener("input", (e) => setState({ text: e.target.value }));
$("#q").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { const k = exactKey(snap?.items || [], e.target.value); if (k) openPanel(k); }
  else if (e.key === "Escape") e.target.blur();
});
function filterEvent(e) {
  const v = state.view;
  if (!(v in FILTER_VIEWS)) return;
  if (e.type === "submit" || (e.type === "keydown" && e.key === "Escape")) document.activeElement?.id === "savename" && document.activeElement.blur();
  if (onFilterEvent(e, v, fstate[v], localStorage)) render();
}
document.addEventListener("submit", filterEvent);
document.addEventListener("change", (e) => {
  filterEvent(e);
  if (e.target.id === "d-kind") setState({ dkind: e.target.value || null });
  else if (e.target.id === "d-status") setState({ dstatus: e.target.value || null });
  else if (e.target.id === "fnd-repo") setState({ frepo: e.target.value || null });
  else if (e.target.id === "fnd-sev") setState({ fsev: e.target.value || null });
  else if (e.target.id === "d-ver") setState({ ver: e.target.value || null });
  else if (e.target.id === "d-diff") setState({ diff: e.target.checked });
});
window.addEventListener("hashchange", () => {
  state = readHash();
  $("#q").value = state.text;
  render();
});
document.addEventListener("click", (e) => {
  filterEvent(e);
  if (e.target.closest("#squad-tog")) return toggleSquad();
  if (e.target.closest("#toggle")) return setCollapsed(!$("#shell").classList.contains("collapsed"));
  const rt = e.target.closest("[data-rtab]");
  if (rt) return setRailTab(rt.dataset.rtab);
  const tab = e.target.closest(".tab");
  if (tab) { e.preventDefault(); return setState({ view: tab.dataset.view }); }
  const t = e.target.closest("[data-toggle]");
  if (t) {
    e.stopPropagation();
    const k = t.dataset.toggle;
    choice.set(k, !shown.get(k));
    return render();
  }
  if (e.target.closest("#close") || e.target.id === "scrim") return closePanel();
  const link = e.target.closest("[data-doclink]");
  if (link) { e.preventDefault(); closePanel(); return setState({ view: "docs", doc: decodeURIComponent(link.getAttribute("href").split("doc=")[1]), ver: null, diff: false }); }
  const drow = e.target.closest("[data-doc]");
  if (drow && !e.target.closest("#panel")) return setState({ doc: drow.dataset.doc, ver: null, diff: false });
  const row = e.target.closest("[data-key]");
  if (row && !e.target.closest("#panel")) openPanel(row.dataset.key);
});
document.addEventListener("keydown", (e) => {
  const cur = e.target.closest?.("[data-rtab]");
  if (cur && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
    const tabs = [...document.querySelectorAll("[data-rtab]")];
    const next = tabs[(tabs.indexOf(cur) + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    e.preventDefault();
    setRailTab(next.dataset.rtab);
    return next.focus();
  }
  if (e.key === "Escape") { filterEvent(e); hideTip(); }
  if (e.key === "`" && !e.target.closest?.("input,select,textarea")) return toggleSquad();
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
  if (e.key === "Escape") closePanel();
  else if (e.key === "[") setCollapsed(!$("#shell").classList.contains("collapsed"));
  else if (e.key === "/") { e.preventDefault(); $("#q").focus(); }
  else if (e.key === "1") setState({ view: "kanban" });
  else if (e.key === "2") setState({ view: "hierarchy" });
  else if (e.key === "3") setState({ view: "docs" });
  else if (e.key === "4") setState({ view: "settings" });
  else if (e.key === "5") setState({ view: "findings" });
  else if (e.key === "Enter" && e.target.dataset?.doc) setState({ doc: e.target.dataset.doc, ver: null, diff: false });
  else if (e.key === "Enter" && e.target.dataset?.key) openPanel(e.target.dataset.key);
});
setInterval(tickClocks, 1000);
connect();
