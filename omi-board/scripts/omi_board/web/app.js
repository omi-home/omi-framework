// omi-board web page: renders /api/board (pushed over /api/events) as Kanban or Hierarchy plus the squad strip.
import { render as markdown } from "./markdown.js";
import {
  ACTIVE_STAGES, COLUMNS, agentRows, columns, containerDone, diffSnapshots, elapsed, exactKey, filterItems, findingCounts, findingRows, flowSteps, stripChips, TASK_KINDS,
  isClosed, isWaiting, modelLabel, money, pipelineItems, railTab as pickRailTab, reworkSummary, stepDetail, stepTip, harnessChip, waitingLabel,
} from "./board.js";
import { showSettings, historyList } from "./settings.js";
import { showQuota } from "./quota.js";
import { FILTER_VIEWS, emptyFilter } from "./filters.js";
import { filterBarHtml, onFilterEvent } from "./filter_bar.js";

const ICON = {
  epic: '<svg class="i" viewBox="0 0 24 24"><path d="m3 20 6.5-11 4 6.5 2.5-4 5 8.5z"/><path d="M9.5 9V3l4 2-4 2"/></svg>',
  nfr: '<svg class="i" viewBox="0 0 24 24"><path d="M4 18a8 8 0 1 1 16 0"/><path d="m12 18 4-5"/></svg>',
  change: '<svg class="i" viewBox="0 0 24 24"><path d="M4 8h15l-3.5-3.5M20 16H5l3.5 3.5"/></svg>',
  chev: '<svg class="i" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>',
  feature: '<svg class="i" viewBox="0 0 24 24"><path d="m12 2 9 5-9 5-9-5 9-5z"/><path d="m3 12 9 5 9-5"/><path d="m3 17 9 5 9-5"/></svg>',
  task: '<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.5 2.5 4.5-5"/></svg>',
  bug: '<svg class="i" viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="13" rx="5"/><path d="M12 7V4M7 12H3m18 0h-4M5 6l3 3m11-3-3 3M5 19l3-3m11 3-3-3"/></svg>',
  chore: '<svg class="i" viewBox="0 0 24 24"><path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.5-2.5z"/></svg>',
  search: '<svg class="i" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/></svg>',
  clock: '<svg class="i" viewBox="0 0 24 24" style="width:13px;height:13px"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  flag: '<svg class="i" viewBox="0 0 24 24" style="width:13px;height:13px"><path d="M5 21V4h11l-1.5 4L16 12H5"/></svg>',
  close: '<svg class="i" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>',
  hier: '<svg class="i" viewBox="0 0 24 24"><path d="M4 5h8M8 12h12M8 19h12M4 5v14"/></svg>',
  doc: '<svg class="i" viewBox="0 0 24 24"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/></svg>',
  gear: '<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9 7 7M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1"/></svg>',
  kanban: '<svg class="i" viewBox="0 0 24 24"><rect x="3" y="4" width="5" height="16" rx="1.5"/><rect x="10" y="4" width="5" height="10" rx="1.5"/><rect x="17" y="4" width="4" height="13" rx="1.5"/></svg>',
};
const STEP_ICON = {
  ready: '<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/></svg>',
  running: '<svg class="i" viewBox="0 0 24 24"><path d="m8 7-5 5 5 5M16 7l5 5-5 5"/></svg>',
  gate: '<svg class="i" viewBox="0 0 24 24"><path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6l-8-3z"/></svg>',
  review: '<svg class="i" viewBox="0 0 24 24"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  merging: '<svg class="i" viewBox="0 0 24 24"><circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="12" r="2.5"/><path d="M6 8.5v7M8 7c5 0 7 2 7.5 3"/></svg>',
  done: '<svg class="i" viewBox="0 0 24 24"><path d="m5 12 4.5 4.5L19 7"/></svg>',
};
// Kinds in display order with their tags (titles are stored without one). Containers group work; leaves are worked.
const KIND_TAG = { epic: "Epic", feature: "FR", nfr: "NFR", change: "CR", task: "Task", bug: "Bug", chore: "Chore" };
export const isLeaf = (x) => TASK_KINDS.includes(x.kind);
const STATUS_LABEL = { todo: "Todo", in_progress: "In progress", in_review: "In review", done: "Done", blocked: "Blocked", cancelled: "Cancelled" };
const STATUS_VAR = { todo: "todo", in_progress: "progress", in_review: "review", done: "done", blocked: "blocked", cancelled: "cancelled" };
const STAGE_STATUS = { ready: "todo", running: "in_progress", fixing: "in_progress", gate: "in_review", review: "in_review", merging: "in_review", done: "done" };
const STEP_COLOR = { running: "var(--st-progress)", gate: "var(--accent)", review: "var(--st-review)", merging: "var(--st-done)" };

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const clock = (iso) => elapsed(iso, Date.now());
const costOf = (x) => x.cost_usd || 0;

let snap = null;
let flash = new Set();
const choice = new Map(); // key -> collapsed, set by the chevron; unset keys follow done state
const shown = new Map(); // key -> collapsed as last rendered
let openKey = null;
let docOpen = false;
const NO_EPIC = "~no-epic";

// ---------- state in location.hash ----------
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
// History tab outside Settings is painted from the quota payload.
const histShown = () => railTab === "history" && state.view !== "settings";
// Filter bar state per view: kept in memory, not in the hash.
const fstate = Object.fromEntries(Object.keys(FILTER_VIEWS).map((v) => [v, { filter: emptyFilter(v), current: null, open: null }]));
function setState(patch) {
  if (patch.view) for (const v in fstate) fstate[v].open = null;
  state = { ...state, ...patch };
  writeHash(state);
  render();
}

// ---------- fragments ----------
const kindIcon = (k) => `<span class="kind ${k}" title="${esc(k)}">${ICON[k] || ICON.task}</span>`;
const tag = (k) => `<span class="ktag ${esc(k)}">${esc(KIND_TAG[k] || k)}</span>`;
const titled = (x) => `${tag(x.kind)}${esc(x.title)}`;
function pill(x, since = x.stage_since) {
  if (isWaiting(x)) {
    return `<span class="pill s-waiting"><span class="d"></span>${waitingLabel({ ...x, stage_since: null })}${since ? ` · <span data-since="${esc(since)}">${clock(since)}</span>` : ""}</span>`;
  }
  const label = STATUS_LABEL[x.status] + (x.stage && x.stage !== "done" && x.stage !== "ready" ? " · " + x.stage : "");
  return `<span class="pill s-${x.status} ${ACTIVE_STAGES.includes(x.stage) ? "active" : ""}"><span class="d"></span>${esc(label)}</span>`;
}
const live = (x) => ACTIVE_STAGES.includes(x.stage) || x.status === "blocked";
const bar = (pct) => `<i data-w="${pct}" style="width:0"></i>`;

function chrome() {
  document.body.innerHTML = `
  <div class="shell" id="shell">
  <nav class="side" aria-label="View">
    <button class="brand" id="toggle" aria-label="Toggle sidebar" aria-expanded="true"><span class="mark">o</span><span class="name"><b>omi-board</b><span id="project"></span></span></button>
    <a class="tab" data-view="kanban" href="#" title="Kanban (1)">${ICON.kanban}<span class="lbl">Kanban</span><kbd>1</kbd></a>
    <a class="tab" data-view="hierarchy" href="#view=hierarchy" title="Hierarchy (2)">${ICON.hier}<span class="lbl">Hierarchy</span><kbd>2</kbd></a>
    <a class="tab" data-view="docs" href="#view=docs" title="Docs (3)">${ICON.doc}<span class="lbl">Docs</span><kbd>3</kbd></a>
    <a class="tab" data-view="findings" href="#view=findings" title="Findings (5)">${ICON.flag}<span class="lbl"><span class="lt"><span class="txt">Findings</span><span class="badge" id="findings-count"></span></span></span><kbd>5</kbd></a>
    <a class="tab" data-view="settings" href="#view=settings" title="Settings (4)">${ICON.gear}<span class="lbl">Settings</span><kbd>4</kbd></a>
    <div class="live off" id="live" title="Server-sent events"><span class="dot"></span><span class="lbl" id="liveTxt">Offline</span></div>
  </nav>
  <div class="right">
  <header class="topbar">
    <select class="filter repo" id="f-repo" aria-label="Repo"></select>
    <label class="search">${ICON.search}<input id="q" placeholder="Search key or title" aria-label="Search"><kbd>/</kbd></label>
    <span></span>
  </header>
  <div class="main">
    <main class="content" id="content"></main>
    <aside class="rail" aria-label="Quota, activity and history">
      <div class="rtabs" role="tablist" aria-label="Rail">
        <button role="tab" id="rt-quota" aria-controls="quota" data-rtab="quota">Quota</button>
        <button role="tab" id="rt-activity" aria-controls="rail-act" data-rtab="activity">Activity</button>
        <button role="tab" id="rt-history" aria-controls="rail-hist" data-rtab="history">History</button>
      </div>
      <ul class="qbody" id="quota" role="tabpanel" aria-labelledby="rt-quota"><li class="faint qmsg">Loading quota…</li></ul>
      <div class="rbody" id="rail-act" role="tabpanel" aria-labelledby="rt-activity"><ul class="events" id="events"></ul></div>
      <div class="rbody" id="rail-hist" role="tabpanel" aria-labelledby="rt-history"></div>
    </aside>
  </div>
  <section class="squadbar" id="strip" aria-label="Squad"></section>
  </div>
  </div>
  <div class="tip" id="tip" role="tooltip"></div>
  <div class="scrim" id="scrim"></div>
  <aside class="panel" id="panel" aria-label="Item detail"></aside>`;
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

// ---------- squad strip ----------
const CHEVRON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg>';
const squadClosed = () => localStorage.getItem("omi-board.squad") === "closed";
const TIP = 'tabindex="0" aria-describedby="tip"';
function flow(item) {
  const steps = flowSteps(item, Date.now());
  const blocked = item.status === "blocked";
  const cur = steps.findIndex((s) => s.state === "now" || s.state === "fail" || s.state === "wait");
  let html = "";
  steps.forEach((s, i) => {
    if (i) html += `<span class="link ${i <= cur ? (i === cur && !blocked && steps[cur].state !== "wait" ? "now" : "done") : ""}"></span>`;
    const live = s.state === "now" || s.state === "fail" || s.state === "wait";
    const sent = s.sentBack ? `<span class="rwn" title="sent back ${s.sentBack}×">↺${s.sentBack}</span>` : "";
    const icon = s.state === "done" ? STEP_ICON.done : s.state === "fail" ? "!" : s.state === "wait" ? "‖" : STEP_ICON[s.id];
    let extra = "";
    if (live) {
      const h = stepDetail(s).harness;
      const chip = h ? harnessChip(h) : null;
      extra = `<span class="meta"><span class="slot">${esc(s.agent)}</span> <span data-since="${esc(item.stage_since || "")}">${clock(item.stage_since)}</span></span>` +
        (chip ? `<span class="hdot" style="--hc:${chip.color}" aria-hidden="true">${esc(chip.mono)}</span>` : "");
    }
    html += `<span class="step ${s.state === "todo" ? "" : s.state}" ${live ? `${TIP} data-tip="${esc(item.key)}"` : ""}><span class="n">${icon}${sent}</span><span class="lbl">${esc(s.label + (s.state === "fail" ? " · blocked" : ""))}</span>${extra}</span>`;
  });
  const color = blocked ? "var(--st-blocked)" : steps[cur]?.state === "wait" ? "var(--st-waiting)" : STEP_COLOR[steps[cur]?.id] || "var(--accent)";
  return `<div class="flow" style="--c:${color}">${html}</div>`;
}
function renderStrip() {
  // Remember focus and the open tooltip: the rows are replaced, the toggle is not.
  const a = document.activeElement;
  const was = a && $("#strip").contains(a) ? { id: a.id, tip: a.dataset?.tip, key: a.classList?.contains("k") } : null;
  const tipOn = tipEl()?.classList.contains("on");
  const items = snap.items;
  const tasks = items.filter(isLeaf);
  const counts = Object.fromEntries(Object.keys(STATUS_LABEL).map((c) => [c, tasks.filter((t) => t.status === c).length]));
  const piped = pipelineItems(tasks);
  // A waiting task keeps its status, so it is not always a pipeline; it still gets its row.
  const flight = [...piped, ...tasks.filter((x) => isWaiting(x) && !piped.includes(x))];
  const pipes = flight.map((x) => {
    const n = reworkSummary(x).total;
    return `<div class="pipe" data-key="${esc(x.key)}">
      <div class="who"><span class="k mono" ${TIP} data-tip="${esc(x.key)}">${esc(x.key)}</span>${isWaiting(x) ? '<span class="badge waiting">waiting</span>' : ""}${x.risk === "high" || x.risk === "medium" ? `<span class="badge ${x.risk}">${x.risk}</span>` : ""}${n ? `<span class="badge rw">↺ ${n}</span>` : ""}</div>
      ${flow(x)}<span class="cost">${money(costOf(x))}</span></div>`;
  }).join("");
  const agents = stripChips(agentRows(tasks)).map(({ agent, row }) => row
    ? `<span class="chip"><span class="chip-slot">${esc(agent)}</span> <b class="mono">${esc(row.key)}</b></span>`
    : '<span class="chip faint">idle</span>').join("");
  const q = snap.queue.map((e) => e.key);
  const t = snap.totals;
  const counted = tasks.filter((x) => !isClosed(x) || x.status === "done");
  const pct = counted.length ? (100 * counts.done) / counted.length : 0;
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
  strip.querySelector(".hinfo").innerHTML = `
      <span class="ttl">Squad · ${flight.length} in flight</span>
      <span class="agents">${agents}</span>
      <span class="faint">queue ${q.length ? q.map(esc).join(", ") : "—"}</span>
      <span class="faint">today ${money(t.today_cost_usd)} · total ${money(t.cost_usd)}</span>
      <span class="progress"><span class="bar"><i style="width:${pct}%"></i></span><span class="txt">${counts.done} / ${counted.length} done</span></span>`;
  bodyEl.innerHTML = pipes || '<div class="idle">Squad is idle</div>';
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

// ---------- step tooltip ----------
const tipEl = () => $("#tip");
function hideTip() { tipEl()?.classList.remove("on"); }
function showTip(el) {
  const item = snap?.items.find((x) => x.key === el.dataset.tip);
  if (!item) return hideTip();
  const steps = flowSteps(item, Date.now());
  const step = steps.find((s) => ["now", "fail", "wait"].includes(s.state)) || steps[0];
  const t = stepTip(item, step, Date.now());
  const chip = step.harness ? harnessChip(step.harness) : null;
  const rows = t.rows.map(([k, v]) => {
    const val = k === "Harness" && chip ? `<span class="hn" style="--hc:${chip.color}"><b>${esc(chip.mono)}</b>${esc(v)}</span>` : esc(v);
    return `<dt>${esc(k)}</dt><dd>${val}</dd>`;
  }).join("");
  const tip = tipEl();
  tip.innerHTML = `<h4>${esc(t.heading)}</h4><div class="tt">${esc(t.title)}</div><dl>${rows}</dl>${t.rework ? `<div class="rwl">↺ rework · ${esc(t.rework)}</div>` : ""}`;
  tip.classList.add("on");
  const r = el.getBoundingClientRect(), b = tip.getBoundingClientRect();
  tip.style.left = Math.min(Math.max(8, r.left + r.width / 2 - b.width / 2), innerWidth - b.width - 8) + "px";
  tip.style.top = (r.top - b.height - 8 >= 8 ? r.top - b.height - 8 : r.bottom + 8) + "px";
}
const onTipEvent = (e) => { const el = e.target.closest?.("[data-tip]"); el ? showTip(el) : hideTip(); };
document.addEventListener("mouseover", onTipEvent);
document.addEventListener("focusin", onTipEvent);
document.addEventListener("focusout", hideTip);

// ---------- events ----------
// A value listing more than 2 paths shows the first 2 and "+N more".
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

// ---------- views ----------
function filterOptions(view) {
  const kinds = view === "hierarchy" ? Object.keys(KIND_TAG) : TASK_KINDS;
  return {
    milestone: (snap.milestones || []).map((m) => m.name),
    kind: kinds.map((k) => [k, KIND_TAG[k]]),
    status: ["todo", "in_progress", "in_review", "blocked", "done", "cancelled"].map((s) => [s, STATUS_LABEL[s]]),
    priority: ["p0", "p1", "p2", "p3"], risk: ["high", "medium", "low"],
    storage: localStorage,
  };
}
// Bar fixed on top, view body below. While the saved-filter name is being typed the bar is left alone (only its count
// is updated) so the text and focus survive a re-render.
function paint(view, body, shown, total) {
  const c = $("#content"), bar = $("#fbar");
  if (document.activeElement?.id === "savename" && bar?.dataset.view === view && $("#vbody")) {
    $(".count", bar).textContent = `${shown} / ${total} items`;
    $("#vbody").innerHTML = body;
    return;
  }
  c.innerHTML = `<div id="fbar" data-view="${view}">${filterBarHtml(view, fstate[view], filterOptions(view), shown, total)}</div><div class="vbody" id="vbody">${body}</div>`;
}
// Leaves (tasks, bugs, chores) under a container, at any depth: a container's progress and cost.
function leavesUnder(key, kids) {
  const out = [];
  for (const c of kids.get(key) || []) (isLeaf(c) ? out.push(c) : out.push(...leavesUnder(c.key, kids)));
  return out;
}
// Epics first, each with its FR/NFR/CR items and their tasks; everything without an epic under "No epic".
function renderHierarchy(items) {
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
    const under = leavesUnder(f.key, allKids).filter((c) => c.status !== "cancelled"), n = under.filter((c) => c.status === "done").length;
    const pct = under.length ? (100 * n) / under.length : 0;
    const folded = fold(f.key, () => containerDone(f, snap.items));
    let html = `<div class="hrow feature item ${f.kind} ${depth ? `child d${depth}` : ""} ${folded ? "collapsed" : ""}" data-key="${esc(f.key)}">
      <button class="chev" data-toggle="${esc(f.key)}" aria-label="Collapse">${ICON.chev}</button>
      <span class="mono muted">${esc(f.key)}</span>
      <span class="title">${kindIcon(f.kind)}<span class="t">${titled(f)}</span></span>
      <span class="progress"><span class="bar">${bar(pct)}</span><span class="txt">${n}/${under.length}</span></span>
      <span></span><span></span><span class="muted">${f.milestone ? `${ICON.flag} ${esc(f.milestone)}` : ""}</span>
      <span class="num">${money(under.reduce((a, c) => a + costOf(c), 0))}</span></div>`;
    if (!folded) for (const c of kids.get(f.key) || []) html += node(c, depth + 1);
    return html;
  };
  const node = (x, depth) => (isLeaf(x) ? leaf(x, depth) : container(x, depth));
  const roots = items.filter((x) => !(x.parent && keys.has(x.parent)));
  for (const e of roots.filter((x) => x.kind === "epic")) rows += node(e, 0);
  const rest = roots.filter((x) => x.kind !== "epic");
  if (rest.length) {
    const open = !fold(NO_EPIC, () => rest.every((x) => isLeaf(x) ? x.status === "done" : containerDone(x, snap.items)));
    rows += `<div class="hrow group ${open ? "" : "collapsed"}"><button class="chev" data-toggle="${NO_EPIC}" aria-label="Collapse">${ICON.chev}</button>
      <span></span><span class="title"><span class="t">No epic</span></span><span class="faint">${rest.length} items</span></div>`;
    if (open) for (const x of rest) rows += node(x, 1);
  }
  paint("hierarchy", `<div class="htable">${head}<div class="hbody">${rows || '<div class="empty">No items match the filters.</div>'}</div></div>`, items.length, snap.items.length);
}
function renderKanban(items) {
  const byKey = new Map(snap.items.map((x) => [x.key, x]));
  const cols = columns(items);
  const card = (c) => {
    const active = ACTIVE_STAGES.includes(c.stage), parent = byKey.get(c.parent);
    const cancelled = c.status === "cancelled";
    const color = { in_progress: "var(--st-progress)", in_review: "var(--st-review)" }[c.status] || "var(--accent)";
    const showStage = cancelled || (c.stage && c.stage !== "done" && c.stage !== "ready") || c.status === "blocked";
    return `<article class="card ${active ? "active" : ""} ${cancelled ? "cancelled" : ""}" style="--c:${color}" data-key="${esc(c.key)}" tabindex="0">
      <div class="top">${kindIcon(c.kind)}<span class="mono">${esc(c.key)}</span>${c.risk === "high" || c.risk === "medium" ? `<span class="badge ${c.risk}">${c.risk}</span>` : ""}</div>
      <div class="ttl">${titled(c)}</div>
      ${parent ? `<div class="parent">${ICON[parent.kind] || ICON.feature}${esc(parent.title)}</div>` : ""}
      <div class="foot">${showStage ? pill(c) : ""}
        ${c.assignee && live(c) ? `<span class="chip-slot">${esc(c.assignee)}</span>` : ""}
        <span class="sp">${c.open_findings ? `<span class="finding" title="open findings">● ${c.open_findings}</span>` : ""}
        ${live(c) && c.stage_since ? `<span data-since="${esc(c.stage_since)}">${ICON.clock} ${clock(c.stage_since)}</span>` : ""}
        <span>${money(costOf(c))}</span></span></div></article>`;
  };
  const shownN = COLUMNS.reduce((a, c) => a + cols[c].length, 0);
  const totalN = snap.items.filter((x) => isLeaf(x) && x.status !== "done" && x.status !== "cancelled").length;
  paint("kanban", `<div class="board">${COLUMNS.map((col) => `
    <section class="col ${col}" style="--c:var(--st-${STATUS_VAR[col]})">
      <header><span class="d"></span>${STATUS_LABEL[col]}<span class="count">${cols[col].length}</span></header>
      <div class="cards">${cols[col].length ? cols[col].map(card).join("") : '<div class="empty">Nothing here</div>'}</div></section>`).join("")}</div>`, shownN, totalN);
}

// ---------- docs ----------
const DOC_STATUS = ["draft", "approved", "superseded"];
const DOC_KIND = ["spec", "plan", "design"];
const docPill = (d) => `<span class="pill dstat-${esc(d.status)}"><span class="d"></span>${esc(d.status)}</span>`;
function renderDocs() {
  const docs = snap.documents.filter((d) => (!state.dkind || d.kind === state.dkind) && (!state.dstatus || d.status === state.dstatus));
  const sel = (id, all, values, cur) => `<select class="filter" id="${id}" aria-label="${all}"><option value="">${all}</option>${
    values.map((v) => `<option value="${v}" ${v === cur ? "selected" : ""}>${v}</option>`).join("")}</select>`;
  const rows = docs.map((d) => `<div class="drow item ${d.path === state.doc ? "sel" : ""}" data-doc="${esc(d.path)}" tabindex="0">
    <span><span class="ktag">${esc(d.kind)}</span></span><span class="title">${esc(d.title)}<span class="faint mono path">${esc(d.path)}</span></span>
    <span>${docPill(d)}</span>
    <span>${d.changed_since_approval ? '<span class="badge high">changed</span>' : ""}${d.missing ? '<span class="badge high">missing</span>' : ""}</span>
    <span class="num">${d.latest}</span><span class="muted" data-ago="${esc(d.updated_at)}">${clock(d.updated_at)}</span></div>`).join("");
  $("#content").innerHTML = `<div class="vbody"><div class="dtools">${sel("d-kind", "All kinds", DOC_KIND, state.dkind)}${sel("d-status", "All statuses", DOC_STATUS, state.dstatus)}</div>
    <div class="dtable"><div class="drow head"><span>Kind</span><span>Title</span><span>Status</span><span>Changed</span><span>Versions</span><span>Updated</span></div>
    <div class="dbody">${rows || '<div class="empty">No documents. Run <span class="mono">doc sync</span>.</div>'}</div></div></div>`;
}
const SEVERITIES = ["risk", "nit", "q"];
function renderFindings() {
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
  $("#content").innerHTML = `<div class="vbody"><div class="dtools">${sel("fnd-repo", "All repos", repos, state.frepo)}${sel("fnd-sev", "All severities", SEVERITIES, state.fsev)}</div>
    <div class="htable"><div class="hrow frow head"><span>Key</span><span>Severity</span><span>Status</span><span>Location</span><span>Text</span><span>Found in</span><span>Planned in</span></div>
    <div class="hbody">${body || '<div class="empty">No unhandled findings</div>'}</div></div></div>`;
}
function diffHtml(text) {
  if (!text) return '<div class="faint">No differences.</div>';
  return `<pre class="diff">${text.split("\n").map((l) => {
    const cls = l.startsWith("+++") || l.startsWith("---") ? "meta" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "";
    return `<span class="${cls}">${esc(l)}</span>`;
  }).join("\n")}</pre>`;
}
async function refreshDoc() {
  const path = state.doc;
  if (!path || state.view !== "docs") { if (docOpen) closePanel(); return; }
  docOpen = true;
  document.body.classList.add("open");
  const get = async (url) => { const r = await fetch(url); if (!r.ok) throw new Error(r.status); return r.json(); };
  const q = encodeURIComponent(path);
  let d, diff = "";
  try {
    d = await get(`/api/doc?path=${q}${state.ver ? `&version=${encodeURIComponent(state.ver)}` : ""}`);
    if (state.diff) diff = (await get(`/api/doc-diff?path=${q}`)).diff;
  } catch {
    if (state.doc === path) $("#panel").innerHTML = `<div class="scroll"><section>Could not load ${esc(path)}</section></div>`;
    return;
  }
  if (state.doc !== path) return;
  const shown = d.version || d.latest;
  const versions = Array.from({ length: d.latest }, (_, i) => d.latest - i).map((n) =>
    `<option value="${n}" ${n === shown ? "selected" : ""}>v${n}${n === d.approved_number ? " · approved" : ""}${n === d.latest ? " · latest" : ""}</option>`).join("");
  $("#panel").innerHTML = `
    <header><div class="k"><span class="ktag">${esc(d.kind)}</span><span class="mono faint path">${esc(d.path)}</span>
      <button class="close" id="close" aria-label="Close">${ICON.close}</button></div>
      <h3>${esc(d.title)}</h3>
      <div class="tags">${docPill(d)}${d.changed_since_approval ? '<span class="badge high">changed since approval</span>' : ""}${d.missing ? '<span class="badge high">file missing</span>' : ""}
        ${d.superseded_by ? `<a class="mono" href="#view=docs&doc=${encodeURIComponent(d.superseded_by)}">→ ${esc(d.superseded_by)}</a>` : ""}</div>
      <div class="dctl"><label>Version <select id="d-ver" aria-label="Version">${versions}</select></label>
        <label class="check"><input type="checkbox" id="d-diff" ${state.diff ? "checked" : ""} ${d.approved_number ? "" : "disabled"}> Diff vs approved</label></div></header>
    <div class="scroll"><section>${state.diff ? diffHtml(diff) : `<div class="md">${markdown(d.content)}</div>`}</section></div>`;
}

// ---------- detail ----------
function progressText(key) {
  const kids = new Map();
  for (const x of snap?.items || []) if (x.parent) kids.set(x.parent, [...(kids.get(x.parent) || []), x]);
  const all = leavesUnder(key, kids).filter((c) => c.status !== "cancelled");
  return `${all.filter((c) => c.status === "done").length} / ${all.length} tasks done`;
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
    const r = await fetch(`/api/item/${encodeURIComponent(key)}`);
    if (!r.ok) throw new Error(r.status);
    d = await r.json();
  } catch {
    if (openKey === key) $("#panel").innerHTML = `<div class="scroll"><section>Could not load ${esc(key)}</section></div>`;
    return;
  }
  if (openKey !== key) return;
  const feat = !isLeaf(d);
  const item = snap?.items.find((x) => x.key === key) || d;
  const kv = (k, v) => `<dt>${k}</dt><dd>${v}</dd>`;
  $("#panel").innerHTML = `
    <header><div class="k">${kindIcon(d.kind)}<span class="mono">${esc(d.key)}</span>${d.parent ? `<span class="faint">in ${esc(d.parent)}</span>` : ""}
      <button class="close" id="close" aria-label="Close">${ICON.close}</button></div>
      <h3>${titled(d)}</h3>
      <div class="tags">${pill(d, item.stage_since)}${d.risk === "high" || d.risk === "medium" ? `<span class="badge ${d.risk}">${d.risk} risk</span>` : ""}${d.assignee ? `<span class="chip-slot">${esc(d.assignee)}</span>` : ""}</div></header>
    <div class="scroll">
      <section><dl class="kv">${kv("Milestone", esc(d.milestone || "—"))}${kv("Repo", `<span class="mono">${esc(d.repo || "—")}</span>`)}
        ${kv("In stage for", `<span data-since="${esc(item.stage_since || "")}">${clock(item.stage_since) || "—"}</span>`)}${kv("Cost", money(d.totals?.cost_usd))}
        ${feat ? kv("Progress", progressText(d.key)) : kv("Depends on", `<span class="mono">${d.depends_on?.length ? d.depends_on.map(esc).join(", ") : "—"}</span>`)}
        ${d.links?.length ? kv("Links", d.links.map((l) => `<div class="mono" style="font-size:12px">${esc(l.kind)}: ${esc(l.target)}</div>`).join("")) : ""}</dl></section>
      ${d.documents?.length ? `<section><h4>Documents</h4><ul class="files">${d.documents.map((x) => `<li><span class="ktag">${esc(x.kind)}</span> <a class="mono" href="#view=docs&doc=${encodeURIComponent(x.path)}" data-doclink>${esc(x.path)}</a> <span class="faint">${esc(x.status || "not synced")}</span></li>`).join("")}</ul></section>` : ""}
      ${d.body ? `<section><h4>Description</h4><div class="muted" style="white-space:pre-wrap">${esc(d.body)}</div></section>` : ""}
      ${feat ? "" : `${d.files?.length ? `<section><h4>Files</h4><ul class="files mono">${d.files.map((f) => `<li><span class="act">${esc(f.action)}</span>${esc(f.path)}</li>`).join("")}</ul></section>` : ""}
      <section><h4>Agent runs</h4><ul class="runs">${(d.runs || []).map((r) => `<li><span class="chip-slot">${esc(r.slot || "—")}</span><span class="muted">${esc(modelLabel(r.model))}${r.effort ? " · " + esc(r.effort) : ""}</span><span>${esc(r.outcome || "")}</span><span>${money(r.cost_usd)}</span></li>`).join("") || '<li class="faint">No runs yet</li>'}</ul></section>
      ${d.findings?.length ? `<section><h4>Findings</h4><ul class="files">${d.findings.map((f) => `<li><span class="badge" style="color:var(--st-progress)">${esc(f.severity)}</span> ${esc(f.file_path || "")} — ${esc(f.summary || f.title || "")}</li>`).join("")}</ul></section>` : ""}`}
      <section><h4>History</h4><ul class="hist">${(d.history || []).slice().reverse().map((e) => `<li><span class="faint" data-ago="${esc(e.at)}">${clock(e.at)}</span><span>${esc(e.field)}: ${esc(e.old || "–")} → ${esc(e.new)} · ${esc(e.actor)}</span></li>`).join("") || '<li class="faint">—</li>'}</ul></section>
    </div>`;
}

// ---------- render with FLIP ----------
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
  ({ kanban: renderKanban, hierarchy: renderHierarchy, docs: renderDocs, findings: renderFindings, settings: () => showSettings($("#content"), false) })[state.view](items);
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
  // progress bars grow from their previous width: set the width on the next frame so the transition runs
  requestAnimationFrame(() => {
    for (const i of document.querySelectorAll("i[data-w]")) i.style.width = i.dataset.w + "%";
  });
}

// ---------- live data ----------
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
  const es = new EventSource("/api/events");
  const dot = (on) => {
    $("#live").classList.toggle("off", !on);
    $("#liveTxt").textContent = on ? "Live" : "Offline";
  };
  es.onopen = () => dot(true);
  es.onerror = () => dot(false);   // the browser reconnects by itself
  es.addEventListener("board", (e) => {
    dot(true);
    onBoard(JSON.parse(e.data));
  });
}

function tickClocks() {
  for (const el of document.querySelectorAll("[data-since]")) {
    const t = clock(el.dataset.since);
    if (el.lastChild) el.lastChild.textContent = el.children.length ? " " + t : t;
  }
  for (const el of document.querySelectorAll("[data-ago]")) el.textContent = clock(el.dataset.ago);
}

// ---------- start ----------
chrome();
$("#f-repo").addEventListener("change", (e) => setState({ repo: e.target.value || null }));
$("#q").addEventListener("input", (e) => setState({ text: e.target.value }));
$("#q").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { const k = exactKey(snap?.items || [], e.target.value); if (k) openPanel(k); }
  else if (e.key === "Escape") e.target.blur();
});
// Filter bar events (clicks, checkboxes, Esc, save form) for the current view.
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
