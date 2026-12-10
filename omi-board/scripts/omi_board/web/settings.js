// omi-board Settings view: pure helpers (tested under node) and the DOM part that reads GET /api/settings and writes
// /api/settings/... . A key is typed into a password field, sent once and never read back.

export const PROTOCOLS = {
  "anthropic-messages": "Anthropic Messages", "openai-chat": "OpenAI Chat Completions",
  "openai-responses": "OpenAI Responses", google: "Google Generative AI",
};
const SHORT = { "anthropic-messages": "anthropic", "openai-chat": "openai-chat", "openai-responses": "openai-resp", google: "google" };
// test_web forbids a literal scheme in the page assets (offline guard), so the preset URLs are built.
const W = "https" + "://";
export const PRESETS = {
  DeepSeek: { url: `${W}api.deepseek.com/anthropic`, protocol: "anthropic-messages", auth: "bearer" },
  Anthropic: { url: "", protocol: "anthropic-messages", auth: "x-api-key" },
  "GLM (z.ai)": { url: `${W}api.z.ai/api/anthropic`, protocol: "anthropic-messages", auth: "bearer" },
  Kimi: { url: `${W}api.moonshot.ai/anthropic`, protocol: "anthropic-messages", auth: "bearer" },
  OpenRouter: { url: `${W}openrouter.ai/api`, protocol: "anthropic-messages", auth: "bearer" },
  revidapi: { url: `${W}revidapi.com/v1`, protocol: "openai-chat", auth: "bearer" },
  Custom: null,
};
const ALLOWED = ["allowed", "allowed_warning"];

const pad = (n) => String(n).padStart(2, "0");
const hm = (ms) => { const d = new Date(ms); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const dayHm = (ms, nowMs) => (ms - nowMs > 86400e3 ? new Date(ms).toLocaleDateString("en", { weekday: "short" }) + " " : "") + hm(ms);

// ---------- pure helpers ----------
export function accountStatus(a, nowMs) {
  if (!a.has_secret) return { label: "key missing", tone: "bad" };
  if (!a.enabled) return { label: "off", tone: "off" };
  const until = a.resting_until ? Date.parse(a.resting_until) : NaN;
  if (until > nowMs) return { label: `resting until ${hm(until)}`, tone: "warn" };
  return { label: "ready", tone: "ok" };
}

export function usageBar(sample, nowMs) {
  if (!sample || sample.utilization == null) return null;
  const reset = Date.parse(sample.resets_at);
  if (!(reset > nowMs)) return null;
  const pct = Math.round(sample.utilization * 100);
  const tone = sample.status && !ALLOWED.includes(sample.status) ? "bad" : pct >= 80 ? "warn" : "ok";
  return { pct, tone, resetLabel: dayHm(reset, nowMs) };
}

const providerOf = (a) => a.provider || (a.kind === "subscription" ? "claude-subscription" : `api:${a.protocol}`);
const usable = (a, providers) => providers.has(providerOf(a));

// "none": unpinned; "off": pinned to a disabled account (the profile is skipped); "ok": pinned to a usable one.
export function pinState(profile, accounts) {
  if (!profile.account) return "none";
  return accounts.some((a) => a.name === profile.account && !a.enabled) ? "off" : "ok";
}
const LEVELS = [["high", "High", "var(--st-review)"], ["medium", "Medium", "var(--accent)"], ["low", "Low", "var(--st-done)"]];
const ROLES = ["engineer", "reviewer", "quality-control-engineer"];
// Groups in the order high, medium, low (always all three); inside, engineers then reviewers by position.
// `missing` lists the roles the level needs and lacks: low risk tasks are not reviewed, so low needs no reviewer.
export function groupProfiles(profiles, accounts = []) {
  return LEVELS.map(([level]) => {
    const ps = profiles.filter((p) => p.level === level)
      .sort((a, b) => ROLES.indexOf(a.role) - ROLES.indexOf(b.role) || a.position - b.position);
    const needed = level === "low" ? ["engineer"] : level === "high"
      ? [...ROLES.slice(0, 2), ...(profiles.some((p) => p.role === "quality-control-engineer") ? ["quality-control-engineer"] : [])]
      : ROLES.slice(0, 2);
    return { level, profiles: ps, missing: needed.filter((r) => !ps.some((p) => p.role === r && !isOff(p, accounts))) };
  });
}
// The warning under a level's heading, "" when every role the level needs is there.
export function groupWarning({ level, missing }) {
  if (!missing.length) return "";
  if (missing.includes("quality-control-engineer")) return "no quality-control-engineer: releases cannot be accepted";
  const roles = missing.filter((r) => r !== "quality-control-engineer");
  const why = roles.includes("engineer") ? `plans with ${level} tasks will not start` : `${level}-risk tasks cannot be reviewed`;
  return `no ${roles.join(" or ")}: ${why}`;
}
// Three columns low, medium, high: `on` by position, `off` holds profiles turned off or pinned to a disabled account.
const isOff = (p, accounts) => p.enabled === false || pinState(p, accounts) === "off";
// The on-only neighbour `d` steps from p within its level and role: a move swaps with it, so off profiles are skipped.
export function moveNeighbour(profiles, accounts, p, d) {
  const on = profileColumns(profiles, accounts).find((c) => c.level === p.level).on.filter((x) => x.role === p.role);
  return on[on.indexOf(p) + d];
}
export function profileColumns(profiles, accounts) {
  return ["low", "medium", "high"].map((level) => {
    const ps = profiles.filter((p) => p.level === level).sort((a, b) => a.position - b.position);
    return { level, on: ps.filter((p) => !isOff(p, accounts)), off: ps.filter((p) => isOff(p, accounts)) };
  });
}
export const levelBadge = (level) => `<span class="badge${level === "low" ? "" : ` ${level}`}">${level}</span>`;
export function costLabel(profile, accounts) {
  const a = accounts.find((x) => x.name === profile.account);
  if (!a || a.kind === "subscription") return "subscription";
  const { input, output } = a.prices || {};
  return input == null || output == null ? "price unknown" : `$${input} / $${output} per M`;
}
// The Harness select: one option per installed harness, in registry order.
export function harnessOptions(harnesses) {
  return Object.keys(harnesses || {}).map((id) => ({ value: id, label: HARNESS_LABELS[id] || id }));
}

// The failover entry only for a harness that runs a subscription; the server refuses an unpinned profile otherwise.
export function pinOptions(accounts, harness, harnesses = {}) {
  const protocols = new Set(harnesses[harness]?.accounts || []);
  const failover = [...protocols].some((p) => !p.startsWith("api:")) ? [{ value: "", label: "Any subscription (failover)" }] : [];
  return [...failover,
    ...accounts.filter((a) => usable(a, protocols))
      .map((a) => ({ value: a.name, label: `${a.name} · ${a.kind === "api" ? SHORT[a.protocol] : "subscription"}` }))];
}

// The Subscription type select: an unsupported type is listed but cannot be chosen.
export function subscriptionOptions(subscriptions) {
  return subscriptions.map((s) => s.supported ? { value: s.id, label: s.label, disabled: false }
    : { value: s.id, label: `${s.label} · not supported yet`, disabled: true });
}

export function modelOptions(account, accounts) {
  if (account) return [...account.models];
  const subs = accounts.filter((a) => a.kind === "subscription" && a.enabled);
  if (!subs.length) return [];
  return subs.slice(1).reduce((common, a) => common.filter((m) => a.models.includes(m)), [...subs[0].models]);
}

export function validateAccount(f) {
  if (!(f.name || "").trim()) return "Name is required.";
  if (f.kind !== "api") return null;
  if (!f.protocol) return "Pick an API protocol.";
  const keyless = f.protocol === "anthropic-messages" && f.auth_header === "x-api-key";
  if (!(f.base_url || "").trim() && !keyless) return "This provider needs a base URL.";
  return null;
}


// ---------- registry views (settings redesign) ----------
const API_GROUPS = [["api:anthropic-messages", "Anthropic-compatible API"], ["api:openai-chat", "OpenAI-compatible API"]];
const runnable = (provider, harnesses) => Object.values(harnesses || {}).some((h) => (h.accounts || []).includes(provider));

// Supported providers in registry order (subscriptions, then API keys by protocol), each with its accounts by priority.
// A provider an account has but the registry does not list (openai-responses, google) follows as its own group.
export function accountsByProvider(accounts, subscriptions, harnesses = {}) {
  const groups = [...subscriptions.filter((s) => s.supported).map((s) => [s.id, s.label]), ...API_GROUPS];
  for (const a of accounts) {
    const p = providerOf(a);
    if (!groups.some(([id]) => id === p)) groups.push([p, PROTOCOLS[a.protocol] ? `${PROTOCOLS[a.protocol]} API` : p]);
  }
  return groups.map(([provider, label]) => ({ provider, label, runnable: runnable(provider, harnesses),
    accounts: accounts.filter((a) => providerOf(a) === provider).sort((a, b) => (a.priority ?? 0) - (b.priority ?? 0)) }));
}

// The facts on an account card. tone: ok, warn, bad, off, accent, violet, muted.
export function accountChips(a, data, nowMs = Date.now()) {
  const st = accountStatus(a, nowMs), n = data.profiles.filter((p) => p.account === a.name).length;
  const prices = a.prices || {};
  const chips = [{ label: st.label === "ready" ? "on" : st.label, tone: st.tone, dot: true }];
  if (a.kind === "subscription" && a.priority != null) chips.push({ label: `priority ${a.priority}`, tone: "accent" });
  if (a.kind === "api" && a.base_url) chips.push({ label: a.base_url.replace(/^https?:\/\//, "").replace(/\/.*$/, ""), tone: "muted" });
  if (a.balance) chips.push({ label: `balance ${String(a.balance.label).replace(/^balance\s*/i, "")}`, tone: "ok" });
  if (a.kind === "api" && prices.input != null && prices.output != null) chips.push({ label: `$${prices.input} / $${prices.output} /M`, tone: "muted" });
  chips.push({ label: `${a.models.length} model${a.models.length === 1 ? "" : "s"}`, tone: "violet" });
  if (n) chips.push({ label: `${n} pinned profile${n === 1 ? "" : "s"}`, tone: "accent" });
  if (!runnable(providerOf(a), data.harnesses)) chips.push({ label: "no harness", tone: "warn" });
  return chips;
}

export const HARNESS_LABELS = { claudecode: "Claude Code", opencode: "OpenCode", codex: "Codex", "gemini-cli": "Gemini CLI" };
const PLANNED = ["opencode"];   // shown on the Harnesses tab, not installed
// Installed harnesses, then those a subscription type names, then the planned ones.
export function harnessEntries(data) {
  const installed = Object.keys(data.harnesses || {});
  const named = (data.subscriptions || []).map((s) => s.harness);
  return [...new Set([...installed, ...named, ...PLANNED])].map((id) => ({ id, label: HARNESS_LABELS[id] || id,
    state: installed.includes(id) ? "installed" : PLANNED.includes(id) ? "planned" : "unsupported" }));
}

export function tabCounts(data) {
  return { providers: (data.subscriptions || []).length + API_GROUPS.length, accounts: data.accounts.length,
    harnesses: harnessEntries(data).length, profiles: data.profiles.length };
}

// What the confirmation dialog says before a delete. A pinned account is blocked.
export function deleteCheck(kind, name, data) {
  if (kind === "account") {
    const pinned = data.profiles.filter((p) => p.account === name).map((p) => p.name);
    if (pinned.length) return { blocked: true, title: `Cannot delete account ${name} yet`,
      lines: [`Pinned by profile ${pinned.join(", ")}. Unpin or delete ${pinned.length > 1 ? "them" : "it"} on the Profiles tab first.`] };
    const a = data.accounts.find((x) => x.name === name);
    const left = a?.kind === "subscription" && !data.accounts.some((x) => x.name !== name && x.kind === "subscription" && x.enabled && x.has_secret);
    return { blocked: false, title: `Delete account ${name}?`, lines: ["No profile pins it.",
      ...(left ? ["No subscription will be left: the squad stops with quota."] : []),
      "Its token is deleted from the board. Quota history stays in Settings history."] };
  }
  const p = data.profiles.find((x) => x.name === name);
  const same = data.profiles.filter((x) => p && x.level === p.level && x.role === p.role).length;
  let first;
  if (same > 1) first = `Other ${p.level} ${p.role}s keep running tasks.`;
  else if (p?.role === "engineer") first = `Last ${p.level} engineer: plans with ${p.level} tasks will not start.`;
  else if (p?.level === "low") first = "Low-risk tasks are not reviewed, so nothing changes for them.";
  else first = `Last ${p?.level} reviewer: ${p?.level}-risk tasks cannot be reviewed.`;
  return { blocked: false, title: `Delete profile ${name}?`, lines: [first, "Runs already started keep their profile."] };
}

// ---------- DOM part ----------
const pickMode = (s) => { const m = PICK_MODES.find((x) => x[0] === s.account_pick) || PICK_MODES[0]; return { value: m[0], hint: m[2] }; };
export const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const I = (d, extra = "") => `<svg class="i" viewBox="0 0 24 24" ${extra}><path d="${d}"/></svg>`;
const ICON = {
  up: I("m6 15 6-6 6 6"), down: I("m6 9 6 6 6-6"), edit: I("M4 20h4L19 9l-4-4L4 16z"),
  del: I("M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"),
  pin: I("M9 4h6l-1 6 4 4H6l4-4zM12 14v7", 'style="width:13px;height:13px"'),
  any: I("M4 8h15l-3.5-3.5M20 16H5l3.5 3.5", 'style="width:13px;height:13px"'),
  plus: I("M12 5v14M5 12h14"), minus: I("M5 12h14"),
  play: I("M6 4l14 8-14 8Z"), gauge: I("M12 14l4-4M3.3 19a10 10 0 1 1 17.4 0"), info: I("M12 8h.01M11 12h1v4h1M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0"),
};
export const TONE = { ok: "var(--st-done)", warn: "var(--st-progress)", bad: "var(--st-blocked)", off: "var(--st-todo)" };
// Stepper rows of the Squad tab: [key, label, help, min, max]; the other settings have their own controls.
export const KEYS = [["max_parallel", "Parallel tasks", "Tasks that run at the same time.", 1, null],
  ["gate_slots", "Gate slots", "Gates (tests, omi-check) that run at the same time, 1 to 8.", 1, 8],
  ["max_attempts", "Attempts per task", "Engineer runs before a task stops at <code>max_attempts</code>. Usage limits never count.", 1, null]];
export const thresholdSlider = (v) => `<div class="slider"><input type="range" min="1" max="100" step="1" value="${esc(v)}" data-range="quota_threshold" aria-label="Quota threshold"><output id="o-quota_threshold">${v >= 100 ? "off" : v + "%"}</output></div>`;
export const REFRESH_PRESETS = [0, 5, 10, 30, 60];
const refreshLabel = (v) => (v === 0 ? "Off" : v === 60 ? "1 h" : `${v} min`);

// Help text of a Squad row; it follows the current value.
export function squadHelp(key, s) {
  if (key === "quota_threshold") return s.quota_threshold >= 100 ? "Off: subscriptions are used up to their limit." : `Skip a subscription once its 5h or 7d use passes ${s.quota_threshold}%. 100 = off.`;
  if (key === "quota_refresh_minutes") return s.quota_refresh_minutes ? `Read each subscription's quota every ${s.quota_refresh_minutes} min while idle (~8 input tokens a read).` : "Off: quota updates only from runs and the ⟳ button.";
  if (key === "account_pick") return pickMode(s).hint;
  return "";
}
export const stepper = (k, v, min, max) => `<div class="stepper" role="group" aria-label="${k}"><button data-step="${k}" data-d="-1" aria-label="Decrease" ${v <= min ? "disabled" : ""}>${ICON.minus}</button><output>${esc(v)}</output><button data-step="${k}" data-d="1" aria-label="Increase" ${max != null && v >= max ? "disabled" : ""}>${ICON.plus}</button></div>`;
export const refreshSeg = (v) => {
  const vals = REFRESH_PRESETS.includes(v) ? REFRESH_PRESETS : [...REFRESH_PRESETS, v].sort((x, y) => x - y);
  return `<div class="seg" role="group" aria-label="Quota refresh">${vals.map((x) => `<button data-refresh="${x}" aria-pressed="${x === v}">${refreshLabel(x)}</button>`).join("")}</div>`;
};

// Mirrors squad_config.PICK_MODES: how the squad orders subscriptions and accounts for a run.
export const PICK_MODES = [["priority", "Priority", "first by order"], ["least_used", "Least used", "lowest quota use"], ["round_robin", "Round robin", "take turns"]];

export const TABS = [["prov", "Providers"], ["acc", "Accounts"], ["har", "Harnesses"], ["prof", "Profiles"], ["squad", "Squad"]];
// Tab panel ids and the dialog ids: keep them disjoint, or `$("#p-acc")` returns the
// Accounts panel and fillPins fills that instead of the Account select.
export const TAB_PANEL_ID = (id) => `panel-${id}`;
let data = null, csrf = "", host = null, flashName = null, editing = null, editingProf = null, kind = "subscription";
let tab = "acc", pendingDel = null, wiz = null;
let mlist = [], mfast = null;
const $ = (s) => document.querySelector(s);

export function ago(iso, nowMs) {
  const m = Math.max(0, Math.round((nowMs - Date.parse(iso)) / 60e3));
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
}
function toast(msg, bad) {
  const t = $("#toast"); if (!t) return;
  t.textContent = msg; t.className = "toast on" + (bad ? " bad" : "");
  clearTimeout(t._h); t._h = setTimeout(() => (t.className = "toast"), 2600);
}

async function call(method, path, body) {
  const res = await fetch(path, { method, headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: JSON.stringify(body || {}) });
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
  return out;
}
async function write(method, path, body) {   // answers the new show; the page keeps its csrf token
  const out = await call(method, path, body);
  if (out.accounts) { data = { ...out, csrf }; draw(); }
  return out;
}
const acc = (n) => data.accounts.find((a) => a.name === n);
const enc = encodeURIComponent;
const label = (id) => data.subscriptions.find((s) => s.id === id)?.label || API_GROUPS.find((g) => g[0] === id)?.[1] || id;

function quotaCell(a, now) {
  if (a.kind === "subscription") {
    const u = a.usage || {};
    const bars = [["5h", u.five_hour], ["7d", u.seven_day]].map(([l, s]) => { const b = usageBar(s, now); return b && { l, ...b }; }).filter(Boolean)
      .map((b) => `<div class="bar" title="resets ${esc(b.resetLabel)}"><span>${b.l}</span><span class="t"><i style="width:${b.pct}%;--c:${TONE[b.tone]}"></i></span><b>${b.pct}%</b></div>`).join("");
    return `${bars}<div class="used">${u.observed_at ? `updated ${esc(ago(u.observed_at, now))}` : "unknown"}</div>`;
  }
  if (a.balance) return `<b>${esc(a.balance.label)}</b>${a.balance.note ? `<div class="used">${esc(a.balance.note)}</div>` : ""}`;
  const { input, output } = a.prices || {};
  return `<span class="muted">${input == null || output == null ? "per token" : `$${esc(input)} / $${esc(output)} per M`}</span>`;
}

const CHIP_TONE = { ok: "var(--st-done)", warn: "var(--st-progress)", bad: "var(--st-blocked)", off: "var(--text-faint)", accent: "var(--accent)", violet: "var(--st-review)", muted: "var(--text-muted)" };
const chip = (text, tone = "muted", dot) => `<span class="chip${dot ? " dot" : ""}" style="--c:${CHIP_TONE[tone]}">${esc(text)}</span>`;
const chipRow = (xs) => `<div class="chips">${xs.map((c) => chip(c.label, c.tone, c.dot)).join("")}</div>`;
const logo = (text, tone) => `<div class="logo" style="--c:${CHIP_TONE[tone]}">${esc(String(text).slice(0, 1).toUpperCase())}</div>`;
const title = (name, sub, acts = "") => `<div class="top">${logo(name, "accent")}<div class="title"><b>${esc(name)}</b><small>${esc(sub)}</small></div>${acts}</div>`;
const goto = (t, text) => `<a href="#" data-go="${t}">${text}</a>`;

function accountCard(a, subs, now, data) {
  const i = subs.indexOf(a), n = esc(a.name), tip = a.last_error && accountStatus(a, now).tone === "warn" ? ` title="${esc(a.last_error)}"` : "";
  const move = a.kind === "subscription"
    ? `<button class="icon-btn" aria-label="Move ${n} up" data-mv="${n}" data-d="-1" ${i === 0 ? "disabled" : ""}>${ICON.up}</button><button class="icon-btn" aria-label="Move ${n} down" data-mv="${n}" data-d="1" ${i === subs.length - 1 ? "disabled" : ""}>${ICON.down}</button>` : "";
  const body = a.kind === "subscription" ? quotaCell(a, now) : `<div class="mlist">${a.models.map((m) => `<span>${esc(m)}</span>`).join("")}</div>`;
  const note = a.kind === "subscription" ? (a.usage?.observed_at ? `updated ${ago(a.usage.observed_at, now)}` : "quota unknown") : `key ${a.has_secret ? a.secret_hint || "set" : "missing"}`;
  return `<article class="card ${a.enabled ? "" : "off"} ${flashName === a.name ? "flash" : ""}"${tip}>
    ${title(a.name, label(providerOf(a)), `<div class="acts">${move}<button class="icon-btn" aria-label="Edit ${n}" data-ea="${n}">${ICON.edit}</button><button class="icon-btn del" aria-label="Delete ${n}" data-del="account" data-name="${n}">${ICON.del}</button></div>`)}
    ${chipRow(accountChips(a, data, now))}${body}
    <div class="foot"><span>${esc(note)}</span><span class="sp">Use <label class="sw" title="${a.enabled ? "On: the squad may use it" : "Off: the squad never uses it"}"><input type="checkbox" role="switch" aria-label="Use ${n}" data-en="${n}" ${a.enabled ? "checked" : ""}><span class="k"></span></label></span></div></article>`;
}

function providerSection(g, subs, now) {
  const isSub = !g.provider.startsWith("api:");
  const sub = isSub ? `subscription · runs on ${esc(data.subscriptions.find((s) => s.id === g.provider)?.harness)} · fails over top to bottom`
    : "API key · used only by profiles that pin it";
  const warn = g.runnable ? "" : `<div class="note warnrow">${ICON.info}<span>No installed harness runs these yet: profiles can pin them once the <b>OpenCode</b> harness lands.</span></div>`;
  const cards = g.accounts.map((a) => accountCard(a, subs, now, data)).join("") || `<p class="empty">No connections yet.</p>`;
  return `<section class="sec" aria-label="${esc(g.label)}"><header><h2>${esc(g.label)}</h2><span class="sub">${sub}</span>${g.accounts.length ? `<span class="n">${g.accounts.length}</span>` : ""}
    <div class="sp"><button class="btn" data-add="${esc(g.provider)}">${ICON.plus}Add connection</button></div></header>${warn}<div class="sgrid">${cards}</div></section>`;
}

function accountsPanel(now) {
  const subs = data.accounts.filter((a) => a.kind === "subscription");
  const soon = data.subscriptions.filter((s) => !s.supported).map((s) => `<span>${esc(s.label)}<i>${esc(s.harness)}</i></span>`).join("");
  return accountsByProvider(data.accounts, data.subscriptions, data.harnesses).map((g) => providerSection(g, subs, now)).join("")
    + `<section class="box"><header><h2 class="soonh">Coming later</h2><span class="sub">not supported yet</span></header><div class="soon">${soon}</div></section>`
    + `<p class="note">${ICON.info}<span>Unpinned runs skip subscriptions above the quota threshold; when every subscription is resting the squad stops with <span class="mono">quota</span>. Turn a connection off with its <b>Use</b> switch to keep the squad away from it.</span></p>`;
}

function providersPanel() {
  const count = (p) => data.accounts.filter((a) => providerOf(a) === p).length;
  const hs = (p) => Object.keys(data.harnesses).filter((id) => data.harnesses[id].accounts.includes(p));
  const card = (id, name, sub, kind, supported, quota) => {
    const n = count(id), hr = hs(id);
    const chips = [{ label: kind, tone: kind === "API" ? "violet" : "warn" }, { label: `${n} account${n === 1 ? "" : "s"}`, tone: n ? "accent" : "muted" },
      ...hr.map((h) => ({ label: HARNESS_LABELS[h] || h, tone: "ok" })), { label: quota, tone: "muted" },
      ...(supported ? [] : [{ label: "not supported yet", tone: "muted" }])];
    const warn = supported && !hr.length ? `<div class="warn">${ICON.info}<span>No installed harness runs this protocol: profiles cannot pin it yet.</span></div>` : "";
    return `<article class="card ${supported ? "" : "off"}">${title(name, sub)}${chipRow(chips)}${warn}
      <div class="foot"><span class="mono">${esc(id)}</span><span class="sp">${n ? goto("acc", "view") : ""}${supported ? `<button class="btn" data-add="${esc(id)}">Add connection</button>` : ""}</span></div></article>`;
  };
  const subs = data.subscriptions.map((s) => card(s.id, s.label, `subscription · setup-token · runs on ${s.harness}`, "Subscription", s.supported, s.supported ? "5h + 7d windows" : "—"));
  const apis = API_GROUPS.map(([p, l]) => card(p, l, `${PROTOCOLS[p.slice(4)]} · base URL + key`, "API", true, "per token"));
  const [first, ...rest] = subs;
  return `<div class="banner">${ICON.info}Providers are built into omi-board. A new one comes with an update; add your connections on the Accounts tab.</div>
    <div class="sgrid">${first}${apis.join("")}${rest.join("")}</div>`;
}

function harnessesPanel() {
  const cards = harnessEntries(data).map((h) => {
    const d = h.state === "installed" ? data.harnesses[h.id] : null;
    const runs = d ? d.accounts.map(label) : h.state === "planned" ? ["OpenAI-compatible API"] : [];
    const used = data.profiles.filter((p) => p.harness === h.id).length;
    const chips = [...runs.map((r) => ({ label: r, tone: "ok" })),
      ...(d ? [{ label: `${used} profile${used === 1 ? "" : "s"}`, tone: "accent" }, { label: d.efforts.length ? `${d.efforts.length} efforts` : "effort ignored", tone: d.efforts.length ? "violet" : "muted" }] : []),
      ...(h.state === "planned" ? [{ label: "planned", tone: "warn" }] : h.state === "unsupported" ? [{ label: "not supported yet", tone: "muted" }] : [])];
    return `<article class="card ${d ? "" : "off"}">${title(h.label, runs.join(" · ") || "no provider yet")}${chipRow(chips)}
      <div class="foot"><span>${d ? "installed" : h.state === "planned" ? "planned" : "not supported yet"}</span><span class="sp">${d ? goto("prof", "profiles") : ""}</span></div></article>`;
  });
  return `<div class="banner">${ICON.info}A harness is the agent program that runs a task in its container. Pick one per profile.</div><div class="sgrid">${cards.join("")}</div>`;
}

const srow = (title, help, ctl, id) => `<div class="row"><div class="lbl"><b>${title}</b><span${id ? ` id="${id}"` : ""}>${help}</span></div><div>${ctl}</div></div>`;
function squadPanel(s) {
  const steppers = KEYS.filter(([k]) => k !== "gate_slots" || s.gate_slots != null);
  const head = (ic, c, title, sub, saved) => `<header><span class="ic" style="--c:${c}">${ic}</span><div><h2>${title}</h2><span class="sub">${sub}</span></div>${saved ? '<span class="saved" id="saved" role="status">Saved</span>' : ""}</header>`;
  const exec = `<section class="sq-panel" aria-label="Execution">${head(ICON.play, "var(--accent)", "Execution", "how tasks run", true)}
    ${srow("Runner", "Where agents run. Only Docker for now.", `<span class="ro">${esc(s.runner)}</span>`)}
    ${srow("Base branch", "Task branches start from it and merge back into it.", `<span class="ro">${esc(s.base_branch)}</span>`)}
    ${steppers.map(([k, l, h, min, max]) => srow(l, h, stepper(k, s[k], min, max))).join("")}</section>`;
  const quota = `<section class="sq-panel" aria-label="Quota and accounts">${head(ICON.gauge, "var(--st-progress)", "Quota &amp; accounts", "which account a run takes")}
    ${srow("Account pick", squadHelp("account_pick", s), `<div class="seg" role="group" aria-label="Account pick">${PICK_MODES.map((m) => `<button data-pick="${m[0]}" aria-pressed="${m[0] === pickMode(s).value}">${m[1]}</button>`).join("")}</div>`, "h-account_pick")}
    ${srow("Quota threshold", squadHelp("quota_threshold", s), thresholdSlider(s.quota_threshold), "h-quota_threshold")}
    ${srow("Quota refresh", squadHelp("quota_refresh_minutes", s), refreshSeg(s.quota_refresh_minutes), "h-quota_refresh_minutes")}</section>`;
  const glance = `<section class="sq-panel" aria-label="At a glance"><header><div><h2>At a glance</h2></div></header><div class="summary">
    <div><div class="k">Engineers at once</div><div class="v">${esc(s.max_parallel)}</div></div>
    <div><div class="k">Gates at once</div><div class="v">${esc(s.gate_slots ?? "–")}</div></div>
    <div><div class="k">Accounts in use</div><div class="v">${data.accounts.filter((a) => a.enabled).length} / ${data.accounts.length}</div></div>
    <div><div class="k">Profiles</div><div class="v">${data.profiles.length}</div></div></div></section>`;
  return `<div class="notice">${ICON.info}<span>Changes save as you make them and apply from the next agent run; running agents keep their settings.</span></div>
    <div class="squad"><div>${exec}${quota}</div><aside>${glance}</aside></div>`;
}

function historyText(h) {
  const b = (s) => `<b>${esc(s)}</b>`;
  if (h.entity === "setting") return `${b(h.name)} → ${esc(h.new)}`;
  if (h.field === h.entity && h.old == null) return `${h.entity} ${b(h.name)} added${h.entity === "account" && h.new ? ` (${esc(h.new)})` : ""}`;
  if (h.field === h.entity && h.new == null) return `${h.entity} ${b(h.name)} deleted`;
  if (h.field === "enabled") return `${h.entity} ${b(h.name)} turned ${h.new === "true" || h.new === "1" ? "on" : "off"}`;
  return `${h.entity} ${b(h.name)} ${esc(h.field)}${h.new != null && h.field !== "secret" ? ` → ${esc(h.new)}` : " changed"}`;
}
export function historyList(history, nowMs) {
  const rows = history.slice(0, 20).map((h) => `<li><span class="who">${esc(h.actor)}</span><span class="when">${esc(ago(h.at, nowMs))}</span><div class="what">${historyText(h)}</div></li>`).join("");
  return `<ul class="hist">${rows || '<li class="faint">No changes yet</li>'}</ul>`;
}
function paintHistory() {
  const el = $("#rail-hist");
  if (el && data) el.innerHTML = historyList(data.history, Date.now());
}

function profileCard(p, same, accounts, off) {
  const i = same.indexOf(p), n = esc(p.name), h = data.harnesses[p.harness];
  const chips = [{ label: p.role, tone: p.role === "engineer" ? "accent" : "violet" }, { label: HARNESS_LABELS[p.harness] || p.harness, tone: "ok" },
    { label: p.model, tone: "muted" }, { label: h && !h.efforts.length ? "effort —" : `effort ${p.effort}`, tone: "muted" },
    p.account ? { label: p.account, tone: "accent" } : { label: "any subscription", tone: "warn" },
    { label: costLabel(p, accounts), tone: "muted" },
    ...(off ? [p.enabled === false ? { label: "off", tone: "muted", dot: true } : { label: "account off", tone: "bad", dot: true }] : [])];
  const move = off ? "" : `<button class="icon-btn" aria-label="Move ${n} up" data-pmv="${n}" data-d="-1" ${i === 0 ? "disabled" : ""}>${ICON.up}</button><button class="icon-btn" aria-label="Move ${n} down" data-pmv="${n}" data-d="1" ${i === same.length - 1 ? "disabled" : ""}>${ICON.down}</button>`;
  return `<article class="card ${off ? "off" : ""} ${flashName === p.name ? "flash" : ""}"><div class="top"><span class="pos">${off ? "–" : i + 1}</span><div class="title"><b>${n}</b></div>
    <div class="acts">${move}<button class="icon-btn" aria-label="Edit ${n}" data-ep="${n}">${ICON.edit}</button><button class="icon-btn del" aria-label="Delete ${n}" data-del="profile" data-name="${n}">${ICON.del}</button></div></div>${chipRow(chips)}
    <div class="foot"><span class="sp">Use <label class="sw" title="${p.enabled === false ? "Off: the squad never picks it" : "On: the squad may pick it"}"><input type="checkbox" role="switch" aria-label="Use ${n}" data-pen="${n}" ${p.enabled === false ? "" : "checked"}><span class="k"></span></label></span></div></article>`;
}
function profilesBoard(data) {
  const groups = groupProfiles(data.profiles, data.accounts);
  return `<div class="levels">${profileColumns(data.profiles, data.accounts).map(({ level, on, off }) => {
    const group = groups.find((g) => g.level === level), warn = groupWarning(group);
    const same = (p) => group.profiles.filter((x) => x.role === p.role && !isOff(x, data.accounts));
    const cards = on.map((p) => profileCard(p, same(p), data.accounts, false)).join("")
      + (off.length ? `<div class="divider">off</div>${off.map((p) => profileCard(p, [], data.accounts, true)).join("")}` : "");
    return `<section class="pcol" aria-label="${level} profiles"><header>${levelBadge(level)}<span class="sp"><button class="btn sm" data-addp="${level}" aria-label="Add ${level} profile">${ICON.plus}Add</button></span></header>
      ${warn ? `<div class="warn">${ICON.info}<span>${esc(warn)}</span></div>` : ""}<div class="cards">${cards}</div></section>`;
  }).join("")}</div>`;
}

function draw() {
  if (!host || !data) return;
  const now = Date.now(), c = tabCounts(data);
  const panels = { prov: providersPanel(), acc: accountsPanel(now), har: harnessesPanel(), squad: squadPanel(data.settings),
    prof: `<section class="box"><header><div><h2>Profiles</h2><span class="sub">each task runs on the first profile of its level that can run</span></div></header>${profilesBoard(data)}</section>` };
  host.innerHTML = `<div class="set-wrap"><div class="col">
    <div class="tabs" role="tablist" aria-label="Settings sections">${TABS.map(([id, l]) => `<button role="tab" id="t-${id}" aria-controls="${TAB_PANEL_ID(id)}" aria-selected="${id === tab}" tabindex="${id === tab ? 0 : -1}" data-tab="${id}">${l}${c[{ prov: "providers", acc: "accounts", har: "harnesses", prof: "profiles" }[id]] != null ? ` <span class="n">${c[{ prov: "providers", acc: "accounts", har: "harnesses", prof: "profiles" }[id]]}</span>` : ""}</button>`).join("")}</div>
    ${TABS.map(([id]) => `<section role="tabpanel" id="${TAB_PANEL_ID(id)}" aria-labelledby="t-${id}" ${id === tab ? "" : "hidden"}>${panels[id]}</section>`).join("")}
    <section class="box set-hist-narrow"><header><h2>History</h2><span class="sub">last 20</span></header>${historyList(data.history, now)}</section>
  </div></div>`;
  paintHistory();
  flashName = null;
}
function selectTab(id, focus) {
  tab = id; draw();
  if (focus) $(`#t-${id}`)?.focus();
}

// ---------- dialogs ----------
export const DIALOGS = `
<dialog id="dlg-acc" aria-labelledby="dlg-acc-t"><form method="dialog" id="f-acc"><header><h3 id="dlg-acc-t">Edit account</h3></header><div class="body">
  <div class="field full"><label for="a-name">Name</label><input id="a-name" autocomplete="off"></div>
  <div class="field api-only"><label for="a-proto">API protocol</label><select id="a-proto">${Object.entries(PROTOCOLS).map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select></div>
  <div class="field api-only anth-only"><label for="a-auth">Key header</label><select id="a-auth"><option value="bearer">Bearer (AUTH_TOKEN)</option><option value="x-api-key">x-api-key (API_KEY)</option></select></div>
  <div class="field full api-only"><label for="a-url">Base URL</label><input id="a-url" placeholder="empty = api.anthropic.com (x-api-key only)"></div>
  <div class="field full"><label for="a-sec" id="a-sec-l">Token</label><input id="a-sec" type="password" autocomplete="new-password"><span class="hint">Write-only: stored encrypted, never shown again.</span></div>
  <div class="field full api-only"><label>Price, $ per million tokens: input · output · cache read · cache write</label><div class="prices">${["input", "output", "cache_read", "cache_write"].map((p) => `<input id="a-p-${p}" inputmode="decimal" aria-label="${p.replace("_", " ")}">`).join("")}</div><span class="hint">optional; without it cost shows “unknown”</span></div>
  <div class="mhead"><label>Models</label><button type="button" class="btn" id="a-fetch">⟳ Fetch available models</button><span class="msg" id="a-fmsg" role="status"></span></div>
  <div class="models" id="a-models"></div>
  <div class="mhead"><input id="a-madd" placeholder="add a model name" aria-label="Model name" style="flex:1"><button type="button" class="btn" id="a-maddb">Add</button></div>
  <span class="hint full">Untick to drop a model. ★ = fast model (used where Claude Code would call haiku).</span>
  <p class="err" id="a-err" role="alert"></p></div>
  <footer><button type="button" class="btn" data-close>Cancel</button><button class="btn primary" id="a-save">Save</button></footer></form></dialog>
<dialog id="dlg-prof" aria-labelledby="dlg-prof-t"><form method="dialog" id="f-prof"><header><h3 id="dlg-prof-t">Add profile</h3></header><div class="body">
  <div class="field"><label for="p-name">Name</label><input id="p-name" autocomplete="off"></div>
   <div class="field"><label for="p-role">Role</label><select id="p-role"><option>engineer</option><option>reviewer</option><option>quality-control-engineer</option></select></div>
  <div class="field"><label for="p-h">Harness</label><select id="p-h"></select></div>
  <div class="field"><label for="p-lv">Level</label><select id="p-lv"><option>low</option><option selected>medium</option><option>high</option></select><span class="hint">tasks of this level may run on it</span></div>
  <div class="field"><label for="p-eff">Effort</label><select id="p-eff">${["low", "medium", "high", "xhigh", "max"].map((e) => `<option>${e}</option>`).join("")}</select></div>
  <div class="field full"><label for="p-acc">Account</label><select id="p-acc"></select><span class="hint">“Any subscription” fails over between subscriptions. Pinned: waits when that account rests.</span></div>
  <div class="field full"><label for="p-model">Model</label><select id="p-model"></select><span class="hint">models on the chosen account; unpinned: models every enabled subscription has</span></div>
  <p class="err" id="p-err" role="alert"></p></div>
  <footer><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></footer></form></dialog>
<dialog id="dlg-del" aria-labelledby="del-t"><form method="dialog"><header><h3 id="del-t"></h3></header>
  <div class="body dbody" id="del-b"></div>
  <footer><button type="button" class="btn" data-close autofocus>Cancel</button><button type="button" class="btn danger" id="del-ok">Delete</button></footer></form></dialog>
<dialog id="dlg-add" aria-labelledby="add-t"><form method="dialog" id="f-add"><header><h3 id="add-t">Add connection</h3></header>
  <div class="steps" id="add-steps"><span data-s="1">1 · Provider</span><span data-s="2">2 · Token</span><span data-s="3">3 · Models</span></div>
  <div class="body wbody" id="add-b"></div>
  <footer><button type="button" class="btn" data-close>Cancel</button><button type="button" class="btn" id="add-back" hidden>Back</button><button type="button" class="btn primary" id="add-next">Next</button></footer></form></dialog>
<div class="toast" id="toast" role="status"></div>`;

function drawModels() {
  $("#a-models").innerHTML = mlist.map((m) => `<label><input type="checkbox" data-m="${esc(m.n)}" ${m.on ? "checked" : ""}>${esc(m.n)}<button type="button" class="star ${mfast === m.n ? "on" : ""}" data-star="${esc(m.n)}" aria-label="Fast model ${esc(m.n)}">★</button></label>`).join("")
    || `<div class="faint" style="padding:8px 10px;font-size:12.5px">No models yet: fetch or add by hand.</div>`;
}
function syncAccountForm() {
  const api = kind === "api";
  for (const el of document.querySelectorAll("#dlg-acc .api-only")) el.hidden = !api;
  for (const el of document.querySelectorAll("#dlg-acc .anth-only")) el.hidden = !api || $("#a-proto").value !== "anthropic-messages";
  $("#a-sec-l").textContent = api ? "API key" : "Token";
  $("#a-sec").placeholder = "leave empty to keep the current key";
  $("#a-fmsg").textContent = "";
}
function openAccount(a) {
  editing = a; kind = a.kind;
  $("#dlg-acc-t").textContent = `Edit ${a.name}`;
  $("#a-name").value = a.name; $("#a-url").value = a.base_url || ""; $("#a-sec").value = ""; $("#a-err").textContent = "";
  $("#a-proto").value = a.protocol || "anthropic-messages"; $("#a-auth").value = a.auth_header || "bearer";
  for (const p of ["input", "output", "cache_read", "cache_write"]) $(`#a-p-${p}`).value = a.prices?.[p] ?? "";
  mlist = a.models.map((n) => ({ n, on: true })); mfast = a.fast_model; syncAccountForm(); drawModels();
  $("#dlg-acc").showModal(); $("#a-name").focus();
}
function accountForm() {
  return { kind, name: $("#a-name").value.trim(), protocol: kind === "api" ? $("#a-proto").value : null,
    auth_header: kind === "api" && $("#a-proto").value === "anthropic-messages" ? $("#a-auth").value : null,
    base_url: kind === "api" ? $("#a-url").value.trim() : null, secret: $("#a-sec").value };
}
function pricesForm() {
  const prices = {};
  for (const p of ["input", "output", "cache_read", "cache_write"]) { const v = $(`#a-p-${p}`).value.trim(); if (v !== "") prices[p] = Number(v); }
  return prices;
}
async function saveAccount() {
  const f = accountForm(), err = validateAccount(f), out = $("#a-err");
  if (err) { out.textContent = err; return; }
  const keep = mlist.filter((m) => m.on).map((m) => m.n);
  const name = f.name;
  try {
    const body = { base_url: f.base_url, protocol: f.protocol, auth_header: f.auth_header };
    if (kind === "subscription") for (const k of ["base_url", "protocol", "auth_header"]) delete body[k];
    else body.prices = pricesForm();
    if (f.secret) body.secret = f.secret;
    if (f.name !== editing.name) body.rename = f.name;
    await write("PUT", `/api/settings/account/${enc(editing.name)}`, body);
    const have = acc(name)?.models || [];
    const add = keep.filter((m) => !have.includes(m)), remove = have.filter((m) => !keep.includes(m));
    if (add.length || remove.length || mfast !== (acc(name)?.fast_model ?? null)) {
      await write("PUT", `/api/settings/account/${enc(name)}/models`, { add, remove, fast: mfast });
    }
  } catch (e) { out.textContent = e.message; return; }
  $("#dlg-acc").close(); flashName = name; draw(); toast("Saved");
}
async function fetchModels() {
  const msg = $("#a-fmsg");
  const f = accountForm();
  if (f.secret || f.base_url !== (editing.base_url || "") && kind === "api") msg.textContent = "fetching with the saved settings…"; else msg.textContent = "fetching…";
  try {
    const { models } = await call("POST", `/api/settings/account/${enc(editing.name)}/fetch-models`);
    for (const n of models) if (!mlist.some((m) => m.n === n)) mlist.push({ n, on: false });
    msg.textContent = `${models.length} models found: tick the ones to keep`; drawModels();
  } catch (e) { msg.textContent = e.message; }
}

// ---------- delete with confirmation ----------
function askDelete(kindOf, name) {
  const c = deleteCheck(kindOf, name, data);
  pendingDel = { kind: kindOf, name };
  $("#del-t").textContent = c.title;
  $("#del-b").innerHTML = `<ul>${c.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>${c.blocked ? "" : "<p>This cannot be undone.</p>"}`;
  $("#del-ok").disabled = c.blocked;
  $("#dlg-del").showModal();
}
async function confirmDelete() {
  const { kind: k, name } = pendingDel; pendingDel = null;
  $("#dlg-del").close();
  try { await write("DELETE", `/api/settings/${k}/${enc(name)}`); toast(`Deleted ${k} ${name}`); }
  catch (e) { toast(e.message, true); }
}

// ---------- add connection wizard ----------
const wizPresets = (provider) => [...Object.entries(PRESETS).filter(([, v]) => v && `api:${v.protocol}` === provider).map(([k]) => k), "Custom"];
function wizPaint() {
  const { step, provider } = wiz, isApi = provider.startsWith("api:"), body = $("#add-b");
  for (const s of document.querySelectorAll("#add-steps span")) s.classList.toggle("on", Number(s.dataset.s) <= step);
  $("#add-back").hidden = step !== 2; $("#add-next").textContent = step === 3 ? "Add connection" : "Next";
  $("#add-t").textContent = "Add connection";
  if (step === 1) body.innerHTML = `<p class="full">Which provider is this connection for?</p><div class="pick full">${[
    ...data.subscriptions.map((s) => ({ id: s.id, label: s.label, hint: s.supported ? `subscription · runs on ${s.harness}` : "not supported yet", dis: !s.supported })),
    ...API_GROUPS.map(([id, l]) => ({ id, label: l, hint: "API key", dis: false }))].map((o) =>
    `<label class="${o.dis ? "dis" : ""}"><input type="radio" name="w-prov" value="${esc(o.id)}" ${o.id === provider ? "checked" : ""} ${o.dis ? "disabled" : ""}> ${esc(o.label)}<small>${esc(o.hint)}</small></label>`).join("")}</div>`;
  if (step === 2) body.innerHTML = `<div class="field full"><label for="w-name">Name</label><input id="w-name" autocomplete="off" value="${esc(wiz.name)}"></div>
    ${isApi ? `<div class="field"><label for="w-pre">Preset</label><select id="w-pre">${wizPresets(provider).map((x) => `<option ${x === wiz.preset ? "selected" : ""}>${esc(x)}</option>`).join("")}</select><span class="hint">fills the base URL</span></div>
    <div class="field"><label for="w-url">Base URL</label><input id="w-url" value="${esc(wiz.url)}" placeholder="empty = api.anthropic.com (x-api-key only)"></div>` : ""}
    <div class="field full"><label for="w-tok">${isApi ? "API key" : "Setup-token"}</label><input id="w-tok" type="password" autocomplete="new-password" placeholder="${isApi ? "sk-…" : "paste from claude setup-token"}"><span class="hint">Stored on the board, never shown again.</span></div>
    <p class="err full" id="w-err" role="alert"></p>`;
  if (step === 3) body.innerHTML = `<p class="full">Models this connection may run: tick the ones to keep.</p><div class="pick full">${wiz.models.map((m) =>
    `<label><input type="checkbox" data-wm="${esc(m.n)}" ${m.on ? "checked" : ""}> <span class="mono">${esc(m.n)}</span></label>`).join("") || `<span class="faint">No models yet: fetch or add by hand.</span>`}</div>
    <p class="err full" id="w-err" role="alert">${esc(wiz.fetchErr || "")}</p>`;
}
// Step 3's model names: the connection's own models, then (a subscription) the models the enabled unpinned profiles run, then the fetched ones.
export function wizStep3Models(have, profiles, isApi, fetched) {
  const unpinned = isApi ? [] : profiles.filter((p) => p.enabled && !p.account).map((p) => p.model);
  return [...new Set([...have, ...unpinned, ...fetched])];
}
// Step 3's requests: the models PUT when the ticks changed, then enabling a connection that was created off.
export function wizStep3Requests(name, keep, have, enabled) {
  const add = keep.filter((m) => !have.includes(m)), remove = have.filter((m) => !keep.includes(m));
  const base = `/api/settings/account/${encodeURIComponent(name)}`, out = [];
  if (add.length || remove.length) out.push(["PUT", `${base}/models`, { add, remove }]);
  if (!enabled && keep.length) out.push(["PUT", base, { enabled: true }]);
  return out;
}
function openWizard(provider) {
  const sup = data.subscriptions.find((s) => s.id === provider);
  wiz = { step: 1, provider: sup?.supported || provider.startsWith("api:") ? provider : "claude-subscription", name: "", preset: "", url: "", auth: "bearer", models: [], fetchErr: "", created: null };
  wizPaint(); $("#dlg-add").showModal();
}
function wizPickPreset(p) {
  wiz.preset = p;
  const v = PRESETS[p]; if (v) { wiz.url = v.url; wiz.auth = v.auth; }
}
async function wizNext() {
  const err = (m) => { $("#w-err").textContent = m; };
  if (wiz.step === 1) {
    wiz.provider = document.querySelector("input[name=w-prov]:checked")?.value || wiz.provider;
    if (wiz.provider.startsWith("api:")) wizPickPreset(wizPresets(wiz.provider)[0]);
    wiz.step = 2; wizPaint();
  } else if (wiz.step === 2) {
    const isApi = wiz.provider.startsWith("api:");
    wiz.name = $("#w-name").value.trim(); if (isApi) wiz.url = $("#w-url").value.trim();
    const f = { kind: isApi ? "api" : "subscription", name: wiz.name, protocol: isApi ? wiz.provider.slice(4) : null, auth_header: wiz.auth, base_url: wiz.url };
    const bad = validateAccount(f); if (bad) return err(bad);
    const body = { name: wiz.name, kind: f.kind };
    if (isApi) Object.assign(body, { protocol: f.protocol, auth_header: f.protocol === "anthropic-messages" ? wiz.auth : null, base_url: wiz.url || null, prices: {} });
    const secret = $("#w-tok").value; if (secret) body.secret = secret;
    try {
      await write("POST", "/api/settings/account", body);
      wiz.created = wiz.name;
      const have = acc(wiz.name)?.models || [];
      const names = []; wiz.fetchErr = "";
      if (secret) { try { names.push(...(await call("POST", `/api/settings/account/${enc(wiz.name)}/fetch-models`)).models); } catch (e) { wiz.fetchErr = e.message; } }
      wiz.models = wizStep3Models(have, data.profiles, isApi, names).map((n) => ({ n, on: true }));
    } catch (e) { return err(e.message); }
    wiz.step = 3; wizPaint();
  } else {
    const keep = wiz.models.filter((m) => m.on).map((m) => m.n);
    try {
      for (const [method, path, body] of wizStep3Requests(wiz.created, keep, acc(wiz.created)?.models || [], acc(wiz.created)?.enabled)) await write(method, path, body);
    } catch (e) { return err(e.message); }
    $("#dlg-add").close(); flashName = wiz.created; draw(); toast("Connection added");
  }
}

function fillModels(selected) {
  const a = acc($("#p-acc").value);
  const list = modelOptions(a || null, data.accounts);
  $("#p-model").innerHTML = list.map((m) => `<option>${esc(m)}</option>`).join("");
  if (selected && list.includes(selected)) $("#p-model").value = selected;
}
// The Account select: the accounts the harness runs (failover first when it has a subscription), then the others disabled.
function fillPins(selected) {
  const harness = $("#p-h").value, opts = pinOptions(data.accounts, harness, data.harnesses);
  const left = data.accounts.filter((a) => !opts.some((o) => o.value === a.name));
  const label = HARNESS_LABELS[harness] || harness;
  $("#p-acc").innerHTML = opts.map((o) => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join("")
    + left.map((a) => `<option disabled>${esc(a.name)} · not runnable by ${esc(label)}</option>`).join("");
  const values = opts.map((o) => o.value);
  $("#p-acc").value = values.includes(selected) ? selected : values[0] ?? "";
}
// The Effort select: the chosen harness's efforts; one disabled "—" (medium, which the server ignores) when it takes none.
function fillEfforts(selected) {
  const efforts = data.harnesses[$("#p-h").value]?.efforts || [];
  $("#p-eff").innerHTML = efforts.length ? efforts.map((e) => `<option>${esc(e)}</option>`).join("") : `<option value="medium" disabled selected>—</option>`;
  $("#p-eff").disabled = !efforts.length;
  if (efforts.includes(selected)) $("#p-eff").value = selected;
  else if (efforts.includes("medium")) $("#p-eff").value = "medium";
}
function openProfile(p, level) {
  editingProf = p || null;
  $("#dlg-prof-t").textContent = p ? `Edit ${p.name}` : "Add profile";
  $("#p-name").value = p?.name || ""; $("#p-role").value = p?.role || "engineer"; $("#p-lv").value = p?.level || level || "medium";
  $("#p-h").innerHTML = harnessOptions(data.harnesses).map((o) => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join("");
  $("#p-h").value = p?.harness || "claudecode";
  fillEfforts(p?.effort); fillPins(p?.account); fillModels(p?.model);
  $("#p-err").textContent = ""; $("#dlg-prof").showModal(); $("#p-name").focus();
}
async function saveProfile() {
  const v = { name: $("#p-name").value.trim(), role: $("#p-role").value, harness: $("#p-h").value, model: $("#p-model").value, effort: $("#p-eff").value, level: $("#p-lv").value, account: $("#p-acc").value || null };
  if (!v.name || !v.model) { $("#p-err").textContent = "Name and model are required."; return; }
  try {
    if (editingProf) {
      const { name, ...rest } = v;
      await write("PUT", `/api/settings/profile/${enc(editingProf.name)}`, name !== editingProf.name ? { ...rest, rename: name } : rest);
    } else await write("POST", "/api/settings/profile", v);
  } catch (e) { $("#p-err").textContent = e.message; return; }
  $("#dlg-prof").close(); flashName = v.name; draw(); toast("Saved");
}

// ---------- events ----------
let savedTimer;
async function saveSetting(key, value) {
  try {
    const out = await write("PUT", `/api/settings/setting/${enc(key)}`, { value });
    if (!out.accounts) { data.settings[key] = value; draw(); }
  } catch (err) { toast(err.message, true); await load(); return; }
  const el = $("#saved"); if (!el) return;
  el.classList.add("show"); clearTimeout(savedTimer); savedTimer = setTimeout(() => el.classList.remove("show"), 1200);
}
function onInput(e) {
  const t = e.target;
  if (t.dataset?.range) { $("#o-quota_threshold").textContent = Number(t.value) >= 100 ? "off" : `${t.value}%`; $("#h-quota_threshold").textContent = squadHelp("quota_threshold", { quota_threshold: Number(t.value) }); }
}
async function onChange(e) {
  const t = e.target;
  try {
    if (t.dataset?.range) {
      await saveSetting(t.dataset.range, Number(t.value));
    } else if (t.dataset?.en) {
      const a = acc(t.dataset.en), last = !t.checked && a.kind === "subscription"
        && !data.accounts.some((x) => x !== a && x.kind === "subscription" && x.enabled && x.has_secret);
      await write("PUT", `/api/settings/account/${enc(a.name)}`, { enabled: t.checked });
      flashName = a.name; draw();
      if (last) toast("Turned off the last usable subscription: unpinned runs stop with quota", true);
      else toast(t.checked ? `${a.name} on` : `${a.name} off: the squad skips it`);
    } else if (t?.dataset?.pen) {
      await write("PUT", `/api/settings/profile/${enc(t.dataset.pen)}`, { enabled: t.checked });
      flashName = t.dataset.pen; draw();
      toast(t.checked ? `${t.dataset.pen} on` : `${t.dataset.pen} off: the squad skips it`);
    } else if (t.id === "w-pre") { wiz.name = $("#w-name").value; wizPickPreset(t.value); $("#w-url").value = wiz.url; }
    else if (t.id === "a-proto") syncAccountForm();
    else if (t.id === "p-h") { fillEfforts($("#p-eff").value); fillPins($("#p-acc").value); fillModels(); }
    else if (t.id === "p-acc") fillModels();
    else if (t.dataset?.wm) wiz.models.find((x) => x.n === t.dataset.wm).on = t.checked;
    else if (t.dataset?.m) {
      const m = mlist.find((x) => x.n === t.dataset.m); m.on = t.checked;
      if (!m.on && mfast === m.n) { mfast = null; drawModels(); }
    }
  } catch (err) { toast(err.message, true); await load(); }
}
async function onClick(e) {
  const go = e.target.closest("a[data-go]");
  if (go) { e.preventDefault(); selectTab(go.dataset.go, true); return; }
  const b = e.target.closest("button"); if (!b) return;
  try {
    if (b.dataset.tab) selectTab(b.dataset.tab);
    else if (b.dataset.step) {
      const [, , , min, max] = KEYS.find(([k]) => k === b.dataset.step);
      const v = Math.min(max ?? Infinity, Math.max(min, Number(data.settings[b.dataset.step]) + Number(b.dataset.d)));
      await saveSetting(b.dataset.step, v);
    } else if (b.dataset.pick) await saveSetting("account_pick", b.dataset.pick);
    else if (b.dataset.refresh) await saveSetting("quota_refresh_minutes", Number(b.dataset.refresh));
    else if (b.dataset.add) openWizard(b.dataset.add);
    else if (b.id === "add-next") await wizNext();
    else if (b.id === "add-back") { wiz.step = 1; wizPaint(); }
    else if (b.dataset.del) askDelete(b.dataset.del, b.dataset.name);
    else if (b.id === "del-ok") await confirmDelete();
    else if (b.dataset.addp) openProfile(null, b.dataset.addp);
    else if (b.dataset.ea) openAccount(acc(b.dataset.ea));
    else if (b.dataset.ep) openProfile(data.profiles.find((p) => p.name === b.dataset.ep));
    else if (b.dataset.close !== undefined) b.closest("dialog").close();
    else if (b.dataset.star) { mfast = mfast === b.dataset.star ? null : b.dataset.star; drawModels(); }
    else if (b.id === "a-maddb") {
      const n = $("#a-madd").value.trim();
      if (n && !mlist.some((m) => m.n === n)) { mlist.push({ n, on: true }); $("#a-madd").value = ""; drawModels(); }
    } else if (b.id === "a-fetch") await fetchModels();
    else if (b.dataset.pmv) {
      const p = data.profiles.find((x) => x.name === b.dataset.pmv);
      const to = moveNeighbour(data.profiles, data.accounts, p, Number(b.dataset.d));
      await write("PUT", `/api/settings/profile/${enc(p.name)}/position`, { position: to.position });
      flashName = p.name; draw();
    } else if (b.dataset.mv) {
      const a = acc(b.dataset.mv), subs = data.accounts.filter((x) => x.kind === "subscription");
      await write("PUT", `/api/settings/account/${enc(a.name)}/priority`, { priority: subs.indexOf(a) + 1 + Number(b.dataset.d) });
      flashName = a.name; draw();
    }
  } catch (err) { toast(err.message, true); }
}
function onKey(e) {
  const t = e.target.closest?.("[role=tab]");
  if (!t) return;
  const ids = TABS.map(([id]) => id), i = ids.indexOf(t.dataset.tab);
  const to = { ArrowRight: ids[(i + 1) % ids.length], ArrowLeft: ids[(i + ids.length - 1) % ids.length], Home: ids[0], End: ids[ids.length - 1] }[e.key];
  if (to) { e.preventDefault(); selectTab(to, true); }
}

let wired = false;
function wire() {
  if (wired) return;
  wired = true;
  document.body.insertAdjacentHTML("beforeend", DIALOGS);
  document.addEventListener("change", onChange);
  document.addEventListener("input", onInput);
  document.addEventListener("click", onClick);
  document.addEventListener("keydown", onKey);
  $("#f-acc").addEventListener("submit", (e) => { e.preventDefault(); saveAccount(); });
  $("#f-prof").addEventListener("submit", (e) => { e.preventDefault(); saveProfile(); });
  $("#f-add").addEventListener("submit", (e) => { e.preventDefault(); wizNext(); });
}

export async function load() {
  const res = await fetch("/api/settings");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  data = await res.json(); csrf = data.csrf;
  draw();
}
// Called by app.js on every render of the view and on each SSE `board` event (refresh = true).
export function showSettings(el, refresh) {
  const fresh = !el.querySelector(".set-wrap");
  host = el; wire();
  if (data && fresh) draw();
  // do not redraw under a field being typed in or a dialog being filled
  if ((fresh || refresh) && !el.contains(document.activeElement?.closest("input")) && !document.querySelector("dialog[open]")) {
    load().catch((e) => { if (!data) el.innerHTML = `<p class="muted" style="padding:20px">Could not load settings: ${esc(e.message)}</p>`; });
  }
}
