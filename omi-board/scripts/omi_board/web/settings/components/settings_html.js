// Settings markup: every HTML builder for the Settings page (pure string functions over the show payload).
import { esc } from "../../shared/model/html.js";
import { PROTOCOLS, HARNESS_LABELS, API_GROUPS, TONE, accountChips, accountStatus, accountsByProvider, ago, costLabel, groupProfiles, groupWarning, harnessEntries, isOff, offHoursText, offUntil, profileColumns, providerOf, quotaView } from "../model/settings_model.js";
import { quotaRows } from "./quota_rows.js";

const I = (d, extra = "") => `<svg class="i" viewBox="0 0 24 24" ${extra}><path d="${d}"/></svg>`;
export const ICON = {
  up: I("m6 15 6-6 6 6"), down: I("m6 9 6 6 6-6"), edit: I("M4 20h4L19 9l-4-4L4 16z"),
  del: I("M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"),
  pin: I("M9 4h6l-1 6 4 4H6l4-4zM12 14v7", 'style="width:13px;height:13px"'),
  any: I("M4 8h15l-3.5-3.5M20 16H5l3.5 3.5", 'style="width:13px;height:13px"'),
  plus: I("M12 5v14M5 12h14"), minus: I("M5 12h14"),
  play: I("M6 4l14 8-14 8Z"), gauge: I("M12 14l4-4M3.3 19a10 10 0 1 1 17.4 0"), info: I("M12 8h.01M11 12h1v4h1M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0"),
};
// Stepper rows of the Squad tab: [key, label, help, min, max]; the other settings have their own controls.
export const KEYS = [["max_parallel", "Parallel tasks", "Tasks that run at the same time.", 1, null],
  ["gate_slots", "Gate slots", "Gates (tests, omi-check) that run at the same time, 1 to 8.", 1, 8],
  ["max_attempts", "Attempts per task", "Engineer runs before a task stops at <code>max_attempts</code>. Usage limits never count.", 1, null]];
export const thresholdSlider = (v) => `<div class="slider"><input type="range" min="1" max="100" step="1" value="${esc(v)}" data-range="quota_threshold" aria-label="Quota threshold"><output id="o-quota_threshold">${v >= 100 ? "off" : v + "%"}</output></div>`;
export const REFRESH_PRESETS = [0, 5, 10, 30, 60];
const refreshLabel = (v) => (v === 0 ? "Off" : v === 60 ? "1 h" : `${v} min`);

// Help text of a Squad row; it follows the current value.
export function squadHelp(key, s) {
  if (key === "quota_threshold") return s.quota_threshold >= 100 ? "Off: subscriptions are used up to their limit."
    : s.quota_stop === "on" ? `Give a subscription no new run once its 5h or weekly use passes ${s.quota_threshold}%. 100 = off.`
    : `Use a subscription last once its 5h or weekly use passes ${s.quota_threshold}%. 100 = off.`;
  if (key === "quota_stop") return s.quota_stop === "on"
    ? "At the threshold a subscription rests until its window resets. Running agents go on."
    : "At the threshold a subscription still runs when no other account can.";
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

const label = (ctx, id) => ctx.data.subscriptions.find((s) => s.id === id)?.label || API_GROUPS.find((g) => g[0] === id)?.[1] || id;

const pickMode = (s) => { const m = PICK_MODES.find((x) => x[0] === s.account_pick) || PICK_MODES[0]; return { value: m[0], hint: m[2] }; };

export const levelBadge = (level) => `<span class="badge${level === "low" ? "" : ` ${level}`}">${level}</span>`;

export function quotaCell(a, now) {
  const v = quotaView(a, now);
  if (!v) {
    if (a.kind === "subscription") return `<span class="muted">no quota source</span>`;
    const { input, output } = a.prices || {};
    return `<span class="muted">${input == null || output == null ? "per token" : `$${esc(input)} / $${esc(output)} per M`}</span>`;
  }
  const color = v.tone === "ok" ? "" : ` style="color:${TONE[v.tone]}"`;
  const lines = v.lines.filter((l) => !l.startsWith("updated "));
  const cost = a.usage?.squad?.five_hour?.cost;
  const squad = cost != null ? `<div class="qstate">squad $${cost.toFixed(2)} in 5h</div>` : "";
  return `${quotaRows(v.bars)}${lines.map((l, i) => `<div class="used"${i === 0 ? color : ""}>${esc(l)}</div>`).join("")}${squad}`;
}

// The All models row above a model list (none with no models); settings_page fills its tick state (paintAll).
export const allModelsRow = (id, models) => models.length ? `<label class="all-row"><input type="checkbox" id="${id}"> All models <span class="all-text faint"></span></label>` : "";

const CHIP_TONE = { ok: "var(--st-done)", warn: "var(--st-progress)", bad: "var(--st-blocked)", off: "var(--text-faint)", accent: "var(--accent)", violet: "var(--st-review)", muted: "var(--text-muted)" };
const chip = (text, tone = "muted", dot) => `<span class="chip${dot ? " dot" : ""}" style="--c:${CHIP_TONE[tone]}">${esc(text)}</span>`;
const chipRow = (xs) => `<div class="chips">${xs.map((c) => chip(c.label, c.tone, c.dot)).join("")}</div>`;
const logo = (text, tone) => `<div class="logo" style="--c:${CHIP_TONE[tone]}">${esc(String(text).slice(0, 1).toUpperCase())}</div>`;
const title = (name, sub, acts = "") => `<div class="top">${logo(name, "accent")}<div class="title"><b>${esc(name)}</b><small>${esc(sub)}</small></div>${acts}</div>`;
const goto = (t, text) => `<a href="#" data-go="${t}">${text}</a>`;

function accountCard(a, subs, now, data, ctx) {
  const i = subs.indexOf(a), n = esc(a.name), tip = a.last_error && accountStatus(a, now).tone === "warn" ? ` title="${esc(a.last_error)}"` : "";
  const move = a.kind === "subscription"
    ? `<button class="icon-btn" aria-label="Move ${n} up" data-mv="${n}" data-d="-1" ${i === 0 ? "disabled" : ""}>${ICON.up}</button><button class="icon-btn" aria-label="Move ${n} down" data-mv="${n}" data-d="1" ${i === subs.length - 1 ? "disabled" : ""}>${ICON.down}</button>` : "";
  const models = `<div class="mlist">${a.models.map((m) => `<span>${esc(m)}</span>`).join("")}</div>`;
  const body = a.kind === "subscription" ? quotaCell(a, now) : `${a.quota_source ? quotaCell(a, now) : ""}${models}`;
  const note = a.suggested_source ? `no quota source: set ${a.suggested_source} in Edit` : a.quota_source ? (a.usage?.observed_at ? `updated ${ago(a.usage.observed_at, now)}` : "quota unknown")
    : a.kind === "subscription" ? "quota off" : `key ${a.has_secret ? a.secret_hint || "set" : "missing"}`;
  return `<article class="card ${a.enabled ? "" : "off"} ${ctx.flashName === a.name ? "flash" : ""}"${tip}>
    ${title(a.name, label(ctx, providerOf(a)), `<div class="acts">${move}<button class="icon-btn" aria-label="Edit ${n}" data-ea="${n}">${ICON.edit}</button><button class="icon-btn del" aria-label="Delete ${n}" data-del="account" data-name="${n}">${ICON.del}</button></div>`)}
    ${chipRow(accountChips(a, data, now))}${body}
    <div class="foot"><span>${esc(note)}</span><span class="sp">Use <label class="sw" title="${a.enabled ? "On: the squad may use it" : "Off: the squad never uses it"}"><input type="checkbox" role="switch" aria-label="Use ${n}" data-en="${n}" ${a.enabled ? "checked" : ""}><span class="k"></span></label></span></div></article>`;
}

function providerSection(g, subs, now, ctx) {
  const isSub = !g.provider.startsWith("api:");
  const sub = isSub ? `subscription · runs on ${esc(ctx.data.subscriptions.find((s) => s.id === g.provider)?.harness)} · fails over top to bottom`
    : "API key · used only by profiles that pin it";
  const warn = g.runnable ? "" : `<div class="note warnrow">${ICON.info}<span>No installed harness runs these yet: profiles can pin them once the <b>OpenCode</b> harness lands.</span></div>`;
  const cards = g.accounts.map((a) => accountCard(a, subs, now, ctx.data, ctx)).join("") || `<p class="empty">No connections yet.</p>`;
  return `<section class="sec" aria-label="${esc(g.label)}"><header><h2>${esc(g.label)}</h2><span class="sub">${sub}</span>${g.accounts.length ? `<span class="n">${g.accounts.length}</span>` : ""}
    <div class="sp"><button class="btn" data-add="${esc(g.provider)}">${ICON.plus}Add connection</button></div></header>${warn}<div class="sgrid">${cards}</div></section>`;
}

export function accountsPanel(now, ctx) {
  const subs = ctx.data.accounts.filter((a) => a.kind === "subscription");
  const soon = ctx.data.subscriptions.filter((s) => !s.supported).map((s) => `<span>${esc(s.label)}<i>${esc(s.harness)}</i></span>`).join("");
  return accountsByProvider(ctx.data.accounts, ctx.data.subscriptions, ctx.data.harnesses).map((g) => providerSection(g, subs, now, ctx)).join("")
    + `<section class="box"><header><h2 class="soonh">Coming later</h2><span class="sub">not supported yet</span></header><div class="soon">${soon}</div></section>`
    + `<p class="note">${ICON.info}<span>Unpinned runs skip subscriptions above the quota threshold; when every subscription is resting the squad stops with <span class="mono">quota</span>. Turn a connection off with its <b>Use</b> switch to keep the squad away from it.</span></p>`;
}

export function providersPanel(ctx) {
  const count = (p) => ctx.data.accounts.filter((a) => providerOf(a) === p).length;
  const hs = (p) => Object.keys(ctx.data.harnesses).filter((id) => ctx.data.harnesses[id].accounts.includes(p));
  const card = (id, name, sub, kind, supported, quota) => {
    const n = count(id), hr = hs(id);
    const chips = [{ label: kind, tone: kind === "API" ? "violet" : "warn" }, { label: `${n} account${n === 1 ? "" : "s"}`, tone: n ? "accent" : "muted" },
      ...hr.map((h) => ({ label: HARNESS_LABELS[h] || h, tone: "ok" })), { label: quota, tone: "muted" },
      ...(supported ? [] : [{ label: "not supported yet", tone: "muted" }])];
    const warn = supported && !hr.length ? `<div class="warn">${ICON.info}<span>No installed harness runs this protocol: profiles cannot pin it yet.</span></div>` : "";
    return `<article class="card ${supported ? "" : "off"}">${title(name, sub)}${chipRow(chips)}${warn}
      <div class="foot"><span class="mono">${esc(id)}</span><span class="sp">${n ? goto("acc", "view") : ""}${supported ? `<button class="btn" data-add="${esc(id)}">Add connection</button>` : ""}</span></div></article>`;
  };
  const subs = ctx.data.subscriptions.map((s) => card(s.id, s.label, `subscription · setup-token · runs on ${s.harness}`, "Subscription", s.supported, s.supported ? "5h + weekly windows" : "—"));
  const apis = API_GROUPS.map(([p, l]) => card(p, l, `${PROTOCOLS[p.slice(4)]} · base URL + key`, "API", true, "per token"));
  const [first, ...rest] = subs;
  return `<div class="banner">${ICON.info}Providers are built into omi-board. A new one comes with an update; add your connections on the Accounts tab.</div>
    <div class="sgrid">${first}${apis.join("")}${rest.join("")}</div>`;
}

export function harnessesPanel(ctx) {
  const cards = harnessEntries(ctx.data).map((h) => {
    const d = h.state === "installed" ? ctx.data.harnesses[h.id] : null;
    const runs = d ? d.accounts.map((id) => label(ctx, id)) : h.state === "planned" ? ["OpenAI-compatible API"] : [];
    const used = ctx.data.profiles.filter((p) => p.harness === h.id).length;
    const chips = [...runs.map((r) => ({ label: r, tone: "ok" })),
      ...(d ? [{ label: `${used} profile${used === 1 ? "" : "s"}`, tone: "accent" }, { label: d.efforts.length ? `${d.efforts.length} efforts` : "effort ignored", tone: d.efforts.length ? "violet" : "muted" }] : []),
      ...(h.state === "planned" ? [{ label: "planned", tone: "warn" }] : h.state === "unsupported" ? [{ label: "not supported yet", tone: "muted" }] : [])];
    return `<article class="card ${d ? "" : "off"}">${title(h.label, runs.join(" · ") || "no provider yet")}${chipRow(chips)}
      <div class="foot"><span>${d ? "installed" : h.state === "planned" ? "planned" : "not supported yet"}</span><span class="sp">${d ? goto("prof", "profiles") : ""}</span></div></article>`;
  });
  return `<div class="banner">${ICON.info}A harness is the agent program that runs a task in its container. Pick one per profile.</div><div class="sgrid">${cards.join("")}</div>`;
}

const srow = (title, help, ctl, id) => `<div class="row"><div class="lbl"><b>${title}</b><span${id ? ` id="${id}"` : ""}>${help}</span></div><div>${ctl}</div></div>`;
export function squadPanel(s, ctx) {
  const steppers = KEYS.filter(([k]) => k !== "gate_slots" || s.gate_slots != null);
  const head = (ic, c, title, sub, saved) => `<header><span class="ic" style="--c:${c}">${ic}</span><div><h2>${title}</h2><span class="sub">${sub}</span></div>${saved ? '<span class="saved" id="saved" role="status">Saved</span>' : ""}</header>`;
  const exec = `<section class="sq-panel" aria-label="Execution">${head(ICON.play, "var(--accent)", "Execution", "how tasks run", true)}
    ${srow("Runner", "Where agents run. Only Docker for now.", `<span class="ro">${esc(s.runner)}</span>`)}
    ${srow("Base branch", "Task branches start from it and merge back into it.", `<span class="ro">${esc(s.base_branch)}</span>`)}
    ${steppers.map(([k, l, h, min, max]) => srow(l, h, stepper(k, s[k], min, max))).join("")}
    ${srow("Quality control on host Docker", "Gives the quality control agent this machine's Docker, with all it can reach. Change it with <code>squad-config set quality_control_docker on|off</code>.", `<span class="ro">${esc(s.quality_control_docker)}</span>`)}</section>`;
  const quota = `<section class="sq-panel" aria-label="Quota and accounts">${head(ICON.gauge, "var(--st-progress)", "Quota &amp; accounts", "which account a run takes")}
    ${srow("Account pick", squadHelp("account_pick", s), `<div class="seg" role="group" aria-label="Account pick">${PICK_MODES.map((m) => `<button data-pick="${m[0]}" aria-pressed="${m[0] === pickMode(s).value}">${m[1]}</button>`).join("")}</div>`, "h-account_pick")}
    ${srow("Quota threshold", squadHelp("quota_threshold", s), thresholdSlider(s.quota_threshold), "h-quota_threshold")}
    ${srow("Stop at the threshold", squadHelp("quota_stop", s), `<div class="seg" role="group" aria-label="Stop at the threshold"><button data-stop="off" aria-pressed="${s.quota_stop !== "on"}">Off</button><button data-stop="on" aria-pressed="${s.quota_stop === "on"}">On</button></div>`, "h-quota_stop")}
    ${srow("Quota refresh", squadHelp("quota_refresh_minutes", s), refreshSeg(s.quota_refresh_minutes), "h-quota_refresh_minutes")}</section>`;
  const glance = `<section class="sq-panel" aria-label="At a glance"><header><div><h2>At a glance</h2></div></header><div class="summary">
    <div><div class="k">Engineers at once</div><div class="v">${esc(s.max_parallel)}</div></div>
    <div><div class="k">Gates at once</div><div class="v">${esc(s.gate_slots ?? "–")}</div></div>
    <div><div class="k">Accounts in use</div><div class="v">${ctx.data.accounts.filter((a) => a.enabled).length} / ${ctx.data.accounts.length}</div></div>
    <div><div class="k">Profiles</div><div class="v">${ctx.data.profiles.length}</div></div></div></section>`;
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

function profileCard(p, same, accounts, off, ctx, nowMs) {
  const i = same.indexOf(p), n = esc(p.name), h = ctx.data.harnesses[p.harness];
  const until = offUntil(p, nowMs);
  const chips = [{ label: p.role, tone: p.role === "engineer" ? "accent" : "violet" }, { label: HARNESS_LABELS[p.harness] || p.harness, tone: "ok" },
    { label: p.model, tone: "muted" }, { label: h && !h.efforts.length ? "effort —" : `effort ${p.effort}`, tone: "muted" },
    p.account ? { label: p.account, tone: "accent" } : { label: "any subscription", tone: "warn" },
    { label: costLabel(p, accounts), tone: "muted" },
    ...(off ? [p.enabled === false ? { label: "off", tone: "muted", dot: true } : { label: "account off", tone: "bad", dot: true }] : []),
    ...(until ? [{ label: until, tone: "warn", dot: true }] : [])];
  const move = off ? "" : `<button class="icon-btn" aria-label="Move ${n} up" data-pmv="${n}" data-d="-1" ${i === 0 ? "disabled" : ""}>${ICON.up}</button><button class="icon-btn" aria-label="Move ${n} down" data-pmv="${n}" data-d="1" ${i === same.length - 1 ? "disabled" : ""}>${ICON.down}</button>`;
  const hours = p.off_hours ? `<span>Off hours ${esc(offHoursText(p.off_hours))}</span>` : "";
  return `<article class="card ${off ? "off" : ""} ${ctx.flashName === p.name ? "flash" : ""}"><div class="top"><span class="pos">${off ? "–" : i + 1}</span><div class="title"><b>${n}</b></div>
    <div class="acts">${move}<button class="icon-btn" aria-label="Edit ${n}" data-ep="${n}">${ICON.edit}</button><button class="icon-btn del" aria-label="Delete ${n}" data-del="profile" data-name="${n}">${ICON.del}</button></div></div>${chipRow(chips)}
    <div class="foot">${hours}<span class="sp">Use <label class="sw" title="${p.enabled === false ? "Off: the squad never picks it" : "On: the squad may pick it"}"><input type="checkbox" role="switch" aria-label="Use ${n}" data-pen="${n}" ${p.enabled === false ? "" : "checked"}><span class="k"></span></label></span></div></article>`;
}
export function profilesBoard(data, ctx, nowMs = Date.now()) {
  const groups = groupProfiles(data.profiles, data.accounts);
  return `<div class="levels">${profileColumns(data.profiles, data.accounts).map(({ level, on, off }) => {
    const group = groups.find((g) => g.level === level), warn = groupWarning(group);
    const same = (p) => group.profiles.filter((x) => x.role === p.role && !isOff(x, data.accounts));
    const cards = on.map((p) => profileCard(p, same(p), data.accounts, false, ctx, nowMs)).join("")
      + (off.length ? `<div class="divider">off</div>${off.map((p) => profileCard(p, [], data.accounts, true, ctx, nowMs)).join("")}` : "");
    return `<section class="pcol" aria-label="${level} profiles"><header>${levelBadge(level)}<span class="sp"><button class="btn sm" data-addp="${level}" aria-label="Add ${level} profile">${ICON.plus}Add</button></span></header>
      ${warn ? `<div class="warn">${ICON.info}<span>${esc(warn)}</span></div>` : ""}<div class="cards">${cards}</div></section>`;
  }).join("")}</div>`;
}

export const DIALOGS = `
<dialog id="dlg-acc" aria-labelledby="dlg-acc-t"><form method="dialog" id="f-acc"><header><h3 id="dlg-acc-t">Edit account</h3></header><div class="body">
  <div class="field full"><label for="a-name">Name</label><input id="a-name" autocomplete="off"></div>
  <div class="field api-only"><label for="a-proto">API protocol</label><select id="a-proto">${Object.entries(PROTOCOLS).map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select></div>
  <div class="field api-only anth-only"><label for="a-auth">Key header</label><select id="a-auth"><option value="bearer">Bearer (AUTH_TOKEN)</option><option value="x-api-key">x-api-key (API_KEY)</option></select></div>
  <div class="field full api-only"><label for="a-url">Base URL</label><input id="a-url" placeholder="empty = api.anthropic.com (x-api-key only)"></div>
  <div class="field full"><label for="a-qsrc">Quota source</label><select id="a-qsrc"><option value="">None</option></select><span class="hint">where the board reads this account's quota or balance</span></div>
  <div class="field" id="a-minbal-f" hidden><label for="a-minbal">Minimum balance</label><div class="prices"><input id="a-minbal" inputmode="decimal"><span id="a-minbal-u" class="hint"></span></div><span class="hint">at or under it the squad skips the account</span></div>
  <div class="field full" id="a-qurl-f" hidden><label for="a-qurl">Quota URL</label><input id="a-qurl"><span class="hint">empty = the default; https only</span></div>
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
  <div class="field full"><label for="p-offh">Off hours</label><input id="p-offh" autocomplete="off" placeholder="mon-fri 08:00-11:00,13:00-17:00"><span class="hint">local time; new work goes to the next profile of the level; empty: never off</span></div>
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
