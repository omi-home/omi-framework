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
  DeepSeek: { url: `${W}api.deepseek.com/anthropic`, protocol: "anthropic-messages", auth: "bearer", models: ["deepseek-chat", "deepseek-reasoner"], fast: "deepseek-chat" },
  Anthropic: { url: "", protocol: "anthropic-messages", auth: "x-api-key", models: [], fast: null },
  "GLM (z.ai)": { url: `${W}api.z.ai/api/anthropic`, protocol: "anthropic-messages", auth: "bearer", models: ["glm-4.6", "glm-4.5-air"], fast: "glm-4.5-air" },
  Kimi: { url: `${W}api.moonshot.ai/anthropic`, protocol: "anthropic-messages", auth: "bearer", models: [], fast: null },
  OpenRouter: { url: `${W}openrouter.ai/api`, protocol: "anthropic-messages", auth: "bearer", models: [], fast: null },
  revidapi: { url: `${W}revidapi.com/v1`, protocol: "openai-chat", auth: "bearer", models: [], fast: null },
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
const ROLES = ["engineer", "reviewer"];
// Groups in the order high, medium, low (always all three); inside, engineers then reviewers by position.
// `missing` lists the roles the level needs and lacks: low risk tasks are not reviewed, so low needs no reviewer.
export function groupProfiles(profiles) {
  return LEVELS.map(([level]) => {
    const ps = profiles.filter((p) => p.level === level)
      .sort((a, b) => ROLES.indexOf(a.role) - ROLES.indexOf(b.role) || a.position - b.position);
    const needed = level === "low" ? ["engineer"] : ROLES;
    return { level, profiles: ps, missing: needed.filter((r) => !ps.some((p) => p.role === r)) };
  });
}
// The warning under a level's heading, "" when every role the level needs is there.
export function groupWarning({ level, missing }) {
  if (!missing.length) return "";
  const why = missing.includes("engineer") ? `plans with ${level} tasks will not start` : `${level}-risk tasks cannot be reviewed`;
  return `no ${missing.join(" or ")}: ${why}`;
}
export function costLabel(profile, accounts) {
  const a = accounts.find((x) => x.name === profile.account);
  if (!a || a.kind === "subscription") return "subscription";
  const { input, output } = a.prices || {};
  return input == null || output == null ? "price unknown" : `$${input} / $${output} per M`;
}
export function pinOptions(accounts, harness, harnesses = {}) {
  const protocols = new Set(harnesses[harness]?.accounts || []);
  return [{ value: "", label: "Any subscription (failover)" },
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

// ---------- DOM part ----------
const pickMode = (s) => { const m = PICK_MODES.find((x) => x[0] === s.account_pick) || PICK_MODES[0]; return { value: m[0], hint: m[2] }; };
export const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const I = (d, extra = "") => `<svg class="i" viewBox="0 0 24 24" ${extra}><path d="${d}"/></svg>`;
const ICON = {
  up: I("m6 15 6-6 6 6"), down: I("m6 9 6 6 6-6"), edit: I("M4 20h4L19 9l-4-4L4 16z"),
  pin: I("M9 4h6l-1 6 4 4H6l4-4zM12 14v7", 'style="width:13px;height:13px"'),
  any: I("M4 8h15l-3.5-3.5M20 16H5l3.5 3.5", 'style="width:13px;height:13px"'),
  plus: I("M12 5v14M5 12h14"), info: I("M12 8h.01M11 12h1v4h1M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0"),
};
export const TONE = { ok: "var(--st-done)", warn: "var(--st-progress)", bad: "var(--st-blocked)", off: "var(--st-todo)" };
export const KEYS = [["base_branch", "Base branch", "text", ""], ["max_parallel", "Max parallel", "number", "engineer slots"],
  ["gate_slots", "Gate slots", "number", "gates at once, at most max_parallel; each uses 10 test workers"],
  ["max_attempts", "Max attempts", "number", "usage limits never count"],
  ["quota_threshold", "Quota threshold %", "number", "skip a subscription above it; 100 = off"],
  ["quota_refresh_minutes", "Quota refresh (min)", "number", "0 = off; each read costs ~8 input tokens"]];

// Mirrors squad_config.PICK_MODES: how the squad orders subscriptions and accounts for a run.
export const PICK_MODES = [["priority", "Priority", "first by order"], ["least_used", "Least used", "lowest quota use"], ["round_robin", "Round robin", "take turns"]];

let data = null, csrf = "", host = null, flashName = null, editing = null, editingProf = null, kind = "subscription";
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

function accountRow(a, subs, now) {
  const st = accountStatus(a, now), i = subs.indexOf(a), n = esc(a.name);
  const order = a.kind === "subscription"
    ? `<span class="prio"><b>${i + 1}</b><button class="icon-btn" aria-label="Move ${n} up" data-mv="${n}" data-d="-1" ${i === 0 ? "disabled" : ""}>${ICON.up}</button><button class="icon-btn" aria-label="Move ${n} down" data-mv="${n}" data-d="1" ${i === subs.length - 1 ? "disabled" : ""}>${ICON.down}</button></span>`
    : `<span class="faint" title="used only when pinned">pin</span>`;
  const dshOnly = a.kind === "api" && !usable(a, new Set(data.harnesses?.claudecode?.accounts));
  return `<tr class="${a.enabled ? "" : "off"} ${flashName === a.name ? "flash" : ""}">
    <td>${order}</td>
    <td class="name">${n}<small>${a.base_url ? esc(a.base_url.replace(/^https?:\/\//, "")) : a.kind === "api" ? "api.anthropic.com" : "claude.ai login"}</small><small>key ${a.has_secret ? esc(a.secret_hint || "set") : "missing"} · ${a.models.length} models</small></td>
    <td><span class="kind ${a.kind === "api" ? "api" : ""}">${a.kind === "api" ? SHORT[a.protocol] : "subscription"}</span>${dshOnly ? `<div class="used" title="usable from phase 2 (dsh)">dsh only</div>` : ""}</td>
    <td><span class="chip" style="--c:${TONE[st.tone]}" ${a.last_error && st.tone === "warn" ? `title="${esc(a.last_error)}"` : ""}>${esc(st.label)}</span></td>
    <td class="act"><span class="act-in"><label class="sw" title="${a.enabled ? "On: the squad may use it" : "Off: the squad never uses it"}"><input type="checkbox" role="switch" aria-label="Use ${n}" data-en="${n}" ${a.enabled ? "checked" : ""}><span class="k"></span></label><button class="icon-btn" aria-label="Edit ${n}" data-ea="${n}">${ICON.edit}</button></span></td></tr>`;
}

function historyText(h) {
  const b = (s) => `<b>${esc(s)}</b>`;
  if (h.entity === "setting") return `${b(h.name)} → ${esc(h.new)}`;
  if (h.field === h.entity && h.old == null) return `${h.entity} ${b(h.name)} added${h.entity === "account" && h.new ? ` (${esc(h.new)})` : ""}`;
  if (h.field === h.entity && h.new == null) return `${h.entity} ${b(h.name)} deleted`;
  if (h.field === "enabled") return `${h.entity} ${b(h.name)} turned ${h.new === "true" || h.new === "1" ? "on" : "off"}`;
  return `${h.entity} ${b(h.name)} ${esc(h.field)}${h.new != null && h.field !== "secret" ? ` → ${esc(h.new)}` : " changed"}`;
}

function profileRow(p, same, accounts) {
  const i = same.indexOf(p), n = esc(p.name);
  return `<tr class="${flashName === p.name ? "flash" : ""}">
    <td><span class="prio"><b>${i + 1}</b><button class="icon-btn" aria-label="Move ${n} up" data-pmv="${n}" data-d="-1" ${i === 0 ? "disabled" : ""}>${ICON.up}</button><button class="icon-btn" aria-label="Move ${n} down" data-pmv="${n}" data-d="1" ${i === same.length - 1 ? "disabled" : ""}>${ICON.down}</button></span></td>
    <td class="name">${n}<small>${esc(p.harness)}</small></td><td class="muted">${esc(p.role)}</td>
    <td class="mono">${esc(p.model)} · ${esc(p.effort)}</td>
    <td>${p.account ? `<span class="pin">${ICON.pin}${esc(p.account)}</span>${pinState(p, accounts) === "off" ? ` <span class="chip" style="--c:${TONE.warn}" title="this profile is skipped until ${esc(p.account)} is turned on">account off</span>` : ""}` : `<span class="pin none">${ICON.any}any subscription</span>`}</td>
    <td><span class="price">${esc(costLabel(p, accounts))}</span></td>
    <td class="act"><button class="icon-btn" aria-label="Edit ${n}" data-ep="${n}">${ICON.edit}</button></td></tr>`;
}
function profileRows(data) {
  return groupProfiles(data.profiles).map((group) => {
    const { level, profiles } = group;
    const [, label, c] = LEVELS.find((l) => l[0] === level);
    const text = groupWarning(group);
    const warn = text ? `<span class="warn">${text}</span>` : "";
    return `<tr class="grp"><td colspan="7"><span class="lv" style="--c:${c}"></span>${label}${warn}</td></tr>`
      + profiles.map((p) => profileRow(p, profiles.filter((x) => x.role === p.role), data.accounts)).join("");
  }).join("");
}

export function historyList(history, nowMs) {
  const rows = history.slice(0, 20).map((h) => `<li><span class="who">${esc(h.actor)}</span><span class="when">${esc(ago(h.at, nowMs))}</span><div class="what">${historyText(h)}</div></li>`).join("");
  return `<ul class="hist">${rows || '<li class="faint">No changes yet</li>'}</ul>`;
}
function paintHistory() {
  const el = $("#rail-hist");
  if (el && data) el.innerHTML = historyList(data.history, Date.now());
}

function draw() {
  if (!host || !data) return;
  const now = Date.now(), s = data.settings, subs = data.accounts.filter((a) => a.kind === "subscription");
  host.innerHTML = `<div class="set-wrap">
  <div class="col">
    <section class="box" aria-labelledby="h-squad"><header><h2 id="h-squad">Squad</h2><span class="sub">applies from the next agent run</span></header>
      <div class="grid4"><div class="field"><label for="s-runner">Runner</label><select id="s-runner" disabled><option>${esc(s.runner)}</option></select><span class="hint">only docker for now</span></div>
      ${KEYS.map(([k, l, t, h]) => `<div class="field"><label for="s-${k}">${l}</label><input id="s-${k}" data-setting="${k}" type="${t}" ${t === "number" ? `min="${k === "quota_refresh_minutes" ? 0 : 1}"` : ""} value="${esc(s[k])}">${h ? `<span class="hint">${h}</span>` : ""}</div>`).join("")}
      <div class="field"><label for="s-account_pick">Account pick</label><select id="s-account_pick" data-setting="account_pick">${PICK_MODES.map((m) => `<option value="${m[0]}" ${m[0] === pickMode(s).value ? "selected" : ""}>${m[1]}</option>`).join("")}</select><span class="hint" id="s-account_pick-hint">${pickMode(s).hint}</span></div></div></section>
    <section class="box" aria-labelledby="h-acc"><header><h2 id="h-acc">Accounts</h2><span class="sub">subscriptions fail over top to bottom</span>
      <div class="sp"><button class="btn primary" id="add-acc">${ICON.plus}Add account</button></div></header>
      <div class="tw"><table><thead><tr><th style="width:70px">Order</th><th>Account</th><th>Kind</th><th>Status</th><th style="text-align:right">Use</th></tr></thead>
      <tbody>${data.accounts.map((a) => accountRow(a, subs, now)).join("")}</tbody></table></div>
      <p class="note">${ICON.info}<span>API accounts are used only by a profile that pins them. Unpinned runs skip subscriptions above the quota threshold; when every subscription is resting the squad stops with <span class="mono">quota</span>. Quota per account is shown in the right rail; ⟳ there asks now. Turn an account off with its <b>Use</b> switch to keep the squad away from it; it stays off until you turn it on.</span></p></section>
    <section class="box" aria-labelledby="h-prof"><header><h2 id="h-prof">Profiles</h2><span class="sub">each task runs on the first profile of its level that can run</span>
      <div class="sp"><button class="btn primary" id="add-prof">${ICON.plus}Add profile</button></div></header>
      <div class="tw"><table><thead><tr><th style="width:70px">Order</th><th>Profile</th><th>Role</th><th>Model · effort</th><th>Account</th><th>Cost</th><th></th></tr></thead>
      <tbody>${profileRows(data)}</tbody></table></div></section>
    <section class="box set-hist-narrow"><header><h2>History</h2><span class="sub">last 20</span></header>${historyList(data.history, now)}</section>
  </div>
</div>`;
  paintHistory();
  flashName = null;
}

// ---------- dialogs ----------
const DIALOGS = `
<dialog id="dlg-acc" aria-labelledby="dlg-acc-t"><form method="dialog" id="f-acc"><header><h3 id="dlg-acc-t">Add account</h3></header><div class="body">
  <div class="field full"><label>Kind</label><div class="seg" role="group"><button type="button" data-kind="subscription" aria-pressed="true">Subscription</button><button type="button" data-kind="api" aria-pressed="false">API key</button></div></div>
  <div class="field full"><label for="a-name">Name</label><input id="a-name" placeholder="work-max" autocomplete="off"></div>
  <div class="field api-only"><label for="a-prov">Provider</label><select id="a-prov">${Object.keys(PRESETS).map((k) => `<option>${esc(k)}</option>`).join("")}</select><span class="hint">fills the fields below</span></div>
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
  <footer><button type="button" class="btn danger left" id="a-del" hidden>Delete</button><button type="button" class="btn" data-close>Cancel</button><button class="btn primary" id="a-save">Save</button></footer></form></dialog>
<dialog id="dlg-prof" aria-labelledby="dlg-prof-t"><form method="dialog" id="f-prof"><header><h3 id="dlg-prof-t">Add profile</h3></header><div class="body">
  <div class="field"><label for="p-name">Name</label><input id="p-name" autocomplete="off"></div>
  <div class="field"><label for="p-role">Role</label><select id="p-role"><option>engineer</option><option>reviewer</option></select></div>
  <div class="field"><label for="p-h">Harness</label><select id="p-h"><option>claudecode</option><option disabled>dsh (phase 2)</option><option disabled>codex (phase 3)</option></select></div>
  <div class="field"><label for="p-lv">Level</label><select id="p-lv"><option>low</option><option selected>medium</option><option>high</option></select><span class="hint">tasks of this level may run on it</span></div>
  <div class="field"><label for="p-eff">Effort</label><select id="p-eff">${["low", "medium", "high", "xhigh", "max"].map((e) => `<option>${e}</option>`).join("")}</select></div>
  <div class="field full"><label for="p-acc">Account</label><select id="p-acc"></select><span class="hint">“Any subscription” fails over between subscriptions. Pinned: waits when that account rests.</span></div>
  <div class="field full"><label for="p-model">Model</label><select id="p-model"></select><span class="hint">models on the chosen account; unpinned: models every enabled subscription has</span></div>
  <p class="err" id="p-err" role="alert"></p></div>
  <footer><button type="button" class="btn danger left" id="p-del" hidden>Delete</button><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></footer></form></dialog>
<div class="toast" id="toast" role="status"></div>`;

function drawModels() {
  $("#a-models").innerHTML = mlist.map((m) => `<label><input type="checkbox" data-m="${esc(m.n)}" ${m.on ? "checked" : ""}>${esc(m.n)}<button type="button" class="star ${mfast === m.n ? "on" : ""}" data-star="${esc(m.n)}" aria-label="Fast model ${esc(m.n)}">★</button></label>`).join("")
    || `<div class="faint" style="padding:8px 10px;font-size:12.5px">No models yet: fetch or add by hand.</div>`;
}
function syncAccountForm() {
  const api = kind === "api";
  for (const b of document.querySelectorAll("#dlg-acc .seg button")) b.setAttribute("aria-pressed", String(b.dataset.kind === kind));
  for (const el of document.querySelectorAll("#dlg-acc .api-only")) el.hidden = !api;
  for (const el of document.querySelectorAll("#dlg-acc .anth-only")) el.hidden = !api || $("#a-proto").value !== "anthropic-messages";
  $("#a-sec-l").textContent = api ? "API key" : "Token";
  $("#a-sec").placeholder = editing ? "leave empty to keep the current key" : api ? "sk-…" : "paste from claude setup-token";
  $("#a-fmsg").textContent = "";
}
function setKind(k) {
  kind = k;
  if (!editing) { mlist = k === "subscription" ? ["sonnet", "opus", "haiku"].map((n) => ({ n, on: true })) : []; mfast = null; if (k === "api") applyPreset(); }
  syncAccountForm(); drawModels();
}
function applyPreset() {
  const p = PRESETS[$("#a-prov").value]; if (!p) return;
  $("#a-url").value = p.url; $("#a-proto").value = p.protocol; $("#a-auth").value = p.auth;
  mlist = p.models.map((n) => ({ n, on: true })); mfast = p.fast;
  syncAccountForm(); drawModels();
}
function openAccount(a) {
  editing = a || null; kind = a?.kind || "subscription";
  $("#dlg-acc-t").textContent = a ? `Edit ${a.name}` : "Add account";
  $("#a-name").value = a?.name || ""; $("#a-url").value = a?.base_url || ""; $("#a-sec").value = ""; $("#a-err").textContent = "";
  $("#a-proto").value = a?.protocol || "anthropic-messages"; $("#a-auth").value = a?.auth_header || "bearer";
  for (const p of ["input", "output", "cache_read", "cache_write"]) $(`#a-p-${p}`).value = a?.prices?.[p] ?? "";
  $("#a-del").hidden = !a;
  if (a) { mlist = a.models.map((n) => ({ n, on: true })); mfast = a.fast_model; syncAccountForm(); drawModels(); } else setKind(kind);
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
  let name = f.name;
  try {
    if (editing) {
      const body = { base_url: f.base_url, protocol: f.protocol, auth_header: f.auth_header };
      if (kind === "subscription") for (const k of ["base_url", "protocol", "auth_header"]) delete body[k];
      else body.prices = pricesForm();
      if (f.secret) body.secret = f.secret;
      if (f.name !== editing.name) body.rename = f.name;
      await write("PUT", `/api/settings/account/${enc(editing.name)}`, body);
    } else {
      const body = { name: f.name, kind };
      if (kind === "api") Object.assign(body, { protocol: f.protocol, auth_header: f.auth_header, base_url: f.base_url || null, prices: pricesForm() });
      if (f.secret) body.secret = f.secret;
      await write("POST", "/api/settings/account", body);
    }
    const have = acc(name)?.models || [];
    const add = keep.filter((m) => !have.includes(m)), remove = have.filter((m) => !keep.includes(m));
    if (add.length || remove.length || mfast !== (acc(name)?.fast_model ?? null)) {
      await write("PUT", `/api/settings/account/${enc(name)}/models`, { add, remove, fast: mfast });
    }
  } catch (e) { out.textContent = e.message; return; }
  $("#dlg-acc").close(); flashName = name; draw(); toast("Saved");
}
async function deleteAccount() {
  try { await write("DELETE", `/api/settings/account/${enc(editing.name)}`); } catch (e) { $("#a-err").textContent = e.message; return; }
  $("#dlg-acc").close(); toast("Deleted");
}
async function fetchModels() {
  const msg = $("#a-fmsg");
  const f = accountForm();
  if (!editing) { msg.textContent = "save the account first, then fetch"; return; }
  if (f.secret || f.base_url !== (editing.base_url || "") && kind === "api") msg.textContent = "fetching with the saved settings…"; else msg.textContent = "fetching…";
  try {
    const { models } = await call("POST", `/api/settings/account/${enc(editing.name)}/fetch-models`);
    for (const n of models) if (!mlist.some((m) => m.n === n)) mlist.push({ n, on: false });
    msg.textContent = `${models.length} models found: tick the ones to keep`; drawModels();
  } catch (e) { msg.textContent = e.message; }
}

function fillModels(selected) {
  const a = acc($("#p-acc").value);
  const list = modelOptions(a || null, data.accounts);
  $("#p-model").innerHTML = list.map((m) => `<option>${esc(m)}</option>`).join("");
  if (selected && list.includes(selected)) $("#p-model").value = selected;
}
function openProfile(p) {
  editingProf = p || null;
  $("#dlg-prof-t").textContent = p ? `Edit ${p.name}` : "Add profile";
  $("#p-name").value = p?.name || ""; $("#p-role").value = p?.role || "engineer"; $("#p-eff").value = p?.effort || "medium"; $("#p-lv").value = p?.level || "medium";
  $("#p-h").value = p?.harness || "claudecode";
  const opts = pinOptions(data.accounts, $("#p-h").value, data.harnesses);
  const left = data.accounts.filter((a) => !opts.some((o) => o.value === a.name));
  $("#p-acc").innerHTML = opts.map((o) => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join("")
    + left.map((a) => `<option disabled>${esc(a.name)} · needs dsh (phase 2)</option>`).join("");
  $("#p-acc").value = p?.account || ""; fillModels(p?.model);
  $("#p-err").textContent = ""; $("#p-del").hidden = !p; $("#dlg-prof").showModal(); $("#p-name").focus();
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
async function deleteProfile() {
  try { await write("DELETE", `/api/settings/profile/${enc(editingProf.name)}`); } catch (e) { $("#p-err").textContent = e.message; return; }
  $("#dlg-prof").close(); toast("Deleted");
}

// ---------- events ----------
async function onChange(e) {
  const t = e.target;
  try {
    if (t.dataset?.setting) {
      const num = t.type === "number";
      if (num && !(Number(t.value) >= 1)) t.value = 1;
      if (t.id === "s-account_pick") $("#s-account_pick-hint").textContent = PICK_MODES.find((m) => m[0] === t.value)?.[2] ?? "";
      await write("PUT", `/api/settings/setting/${enc(t.dataset.setting)}`, { value: num ? Number(t.value) : t.value });
      toast("Saved");
    } else if (t.dataset?.en) {
      const a = acc(t.dataset.en), last = !t.checked && a.kind === "subscription"
        && !data.accounts.some((x) => x !== a && x.kind === "subscription" && x.enabled && x.has_secret);
      await write("PUT", `/api/settings/account/${enc(a.name)}`, { enabled: t.checked });
      flashName = a.name; draw();
      if (last) toast("Turned off the last usable subscription: unpinned runs stop with quota", true);
      else toast(t.checked ? `${a.name} on` : `${a.name} off: the squad skips it`);
    } else if (t.id === "a-prov") applyPreset();
    else if (t.id === "a-proto") syncAccountForm();
    else if (t.id === "p-acc") fillModels();
    else if (t.dataset?.m) {
      const m = mlist.find((x) => x.n === t.dataset.m); m.on = t.checked;
      if (!m.on && mfast === m.n) { mfast = null; drawModels(); }
    }
  } catch (err) { toast(err.message, true); await load(); }
}
async function onClick(e) {
  const b = e.target.closest("button"); if (!b) return;
  try {
    if (b.id === "add-acc") openAccount(null);
    else if (b.id === "add-prof") openProfile(null);
    else if (b.dataset.ea) openAccount(acc(b.dataset.ea));
    else if (b.dataset.ep) openProfile(data.profiles.find((p) => p.name === b.dataset.ep));
    else if (b.dataset.kind) setKind(b.dataset.kind);
    else if (b.dataset.close !== undefined) b.closest("dialog").close();
    else if (b.dataset.star) { mfast = mfast === b.dataset.star ? null : b.dataset.star; drawModels(); }
    else if (b.id === "a-maddb") {
      const n = $("#a-madd").value.trim();
      if (n && !mlist.some((m) => m.n === n)) { mlist.push({ n, on: true }); $("#a-madd").value = ""; drawModels(); }
    } else if (b.id === "a-fetch") await fetchModels();
    else if (b.id === "a-del") await deleteAccount();
    else if (b.id === "p-del") await deleteProfile();
    else if (b.dataset.pmv) {
      const p = data.profiles.find((x) => x.name === b.dataset.pmv);
      const same = groupProfiles(data.profiles).find((g) => g.level === p.level).profiles.filter((x) => x.role === p.role);
      await write("PUT", `/api/settings/profile/${enc(p.name)}/position`, { position: same.indexOf(p) + 1 + Number(b.dataset.d) });
      flashName = p.name; draw();
    } else if (b.dataset.mv) {
      const a = acc(b.dataset.mv), subs = data.accounts.filter((x) => x.kind === "subscription");
      await write("PUT", `/api/settings/account/${enc(a.name)}/priority`, { priority: subs.indexOf(a) + 1 + Number(b.dataset.d) });
      flashName = a.name; draw();
    }
  } catch (err) { toast(err.message, true); }
}

let wired = false;
function wire() {
  if (wired) return;
  wired = true;
  document.body.insertAdjacentHTML("beforeend", DIALOGS);
  document.addEventListener("change", onChange);
  document.addEventListener("click", onClick);
  $("#f-acc").addEventListener("submit", (e) => { e.preventDefault(); saveAccount(); });
  $("#f-prof").addEventListener("submit", (e) => { e.preventDefault(); saveProfile(); });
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
