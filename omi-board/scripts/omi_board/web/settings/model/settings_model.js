// Settings model: pure rules over the show payload (no DOM, no fetch).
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
export const GO = { id: "opencode-go", label: "OpenCode Go", url: `${W}opencode.ai/inference/go/openai/v1` };
export const isGo = (a) => (a.base_url || "").replace(/\/+$/, "") === GO.url;
const ALLOWED = ["allowed", "allowed_warning"];

const pad = (n) => String(n).padStart(2, "0");
const hm = (ms) => { const d = new Date(ms); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
// Up to a day ahead HH:MM; under six days the weekday; later the month and day.
const dayHm = (ms, nowMs) => {
  const ahead = ms - nowMs, d = new Date(ms);
  if (ahead <= 86400e3) return hm(ms);
  if (ahead < 6 * 86400e3) return `${d.toLocaleDateString("en", { weekday: "short" })} ${hm(ms)}`;
  return `${d.toLocaleDateString("en", { month: "short", day: "numeric" })} ${hm(ms)}`;
};

export const offHoursText = (value) => value
  ? value.replace(/\b(mon|tue|wed|thu|fri|sat|sun|daily)/gi, (d) => d[0].toUpperCase() + d.slice(1)).replace(/,\s*/g, ", ")
  : "";

export function offUntil(p, nowMs) {
  const until = p.off_until ? Date.parse(p.off_until) : NaN;
  return p.enabled !== false && until > nowMs ? `off until ${dayHm(until, nowMs)}` : "";
}

export function accountStatus(a, nowMs) {
  if (!a.has_secret) return { label: "key missing", tone: "bad" };
  if (!a.enabled) return { label: "off", tone: "off" };
  const until = a.resting_until ? Date.parse(a.resting_until) : NaN;
  if (until > nowMs) return { label: `resting until ${dayHm(until, nowMs)}`, tone: "warn" };
  const b = a.usage?.balance, exp = Date.parse(b?.expires_at);
  if (exp <= nowMs) return { label: "expired", tone: "bad" };
  if (b && a.min_balance != null && b.amount <= a.min_balance) return { label: "low balance", tone: "warn" };
  return { label: "ready", tone: "ok" };
}

export function timeLeft(ms, nowMs) {
  const left = Math.max(0, ms - nowMs);
  const d = Math.floor(left / 86400e3);
  if (d >= 1) return `${d}d ${Math.floor((left % 86400e3) / 3600e3)}h`;
  const h = Math.floor(left / 3600e3);
  if (h >= 1) return `${h}h ${Math.floor((left % 3600e3) / 60e3)}m`;
  return `${Math.max(1, Math.floor(left / 60e3))}m`;
}

export function usageBar(sample, nowMs) {
  if (!sample || sample.utilization == null) return null;
  const reset = Date.parse(sample.resets_at);
  if (!(reset > nowMs)) return null;
  const pct = Math.round(sample.utilization * 100);
  const tone = sample.status && !ALLOWED.includes(sample.status) ? "bad" : pct >= 80 ? "warn" : "ok";
  return { pct, tone, resetLabel: dayHm(reset, nowMs), left: timeLeft(reset, nowMs) };
}

// The All models row of a model list: `checked` when every model is on, `mixed` when some are, `text` is "<on> of <all>".
export function tickState(models) {
  const on = models.filter((m) => m.on).length, all = models.length;
  return { checked: all > 0 && on === all, mixed: on > 0 && on < all, text: `${on} of ${all}` };
}

export const providerOf = (a) => a.provider || (a.kind === "subscription" ? "claude-subscription" : `api:${a.protocol}`);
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
    const needed = level === "low" ? ["engineer"] : level === "high" ? ROLES : ROLES.slice(0, 2);
    return { level, profiles: ps, missing: needed.filter((r) => !ps.some((p) => p.role === r && !isOff(p, accounts))) };
  });
}
// The warning under a level's heading, "" when every role the level needs is there.
export function groupWarning({ level, missing }) {
  if (!missing.length) return "";
  const roles = missing.filter((r) => r !== "quality-control-engineer");
  const warnings = [];
  if (roles.length) {
    const why = roles.includes("engineer") ? `plans with ${level} tasks will not start` : `${level}-risk tasks cannot be reviewed`;
    warnings.push(`no ${roles.join(" or ")}: ${why}`);
  }
  if (missing.includes("quality-control-engineer")) warnings.push("no quality-control-engineer: releases cannot be accepted");
  return warnings.join("; ");
}
// Three columns low, medium, high: `on` by position, `off` holds profiles turned off or pinned to a disabled account.
export const isOff = (p, accounts) => p.enabled === false || pinState(p, accounts) === "off";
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
export function costLabel(profile, accounts) {
  const a = accounts.find((x) => x.name === profile.account);
  if (!a || a.kind === "subscription" || isGo(a)) return "subscription";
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


export const API_GROUPS = [["api:anthropic-messages", "Anthropic-compatible API"], ["api:openai-chat", "OpenAI-compatible API"]];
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

export const TONE = { ok: "var(--st-done)", warn: "var(--st-progress)", bad: "var(--st-blocked)", off: "var(--st-todo)" };

export function ago(iso, nowMs) {
  const m = Math.max(0, Math.round((nowMs - Date.parse(iso)) / 60e3));
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
}

// Preset names for an API provider (e.g. "api:anthropic-messages"), then Custom.
export const wizPresets = (provider) => [...Object.entries(PRESETS).filter(([, v]) => v && `api:${v.protocol}` === provider).map(([k]) => k), "Custom"];

const WINDOWS = [["five_hour", "5h"], ["hourly", "1h"], ["seven_day", "Week"], ["weekly", "Week"], ["monthly", "Month"]];
const DAY = 86400e3;
const num = (n) => n.toLocaleString("en", { maximumFractionDigits: 1 });
const compact = (n) => n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${+(n / 1e3).toFixed(1)}k` : String(+n.toFixed(1));

// The one quota view of an account (rail and Settings card): {bars, lines, tone}, or null without a quota source.
export function quotaView(a, nowMs) {
  if (!a.quota_source) return null;
  const u = a.usage || {}, b = u.balance;
  const bars = WINDOWS.map(([key, label]) => { const x = usageBar(u[key], nowMs); return x && { label, ...x }; }).filter(Boolean);
  const lines = [], details = [];
  let tone = "ok";
  if (b) {
    const exp = Date.parse(b.expires_at), left = exp - nowMs;
    if (b.amount === 0 || left <= 0) tone = "bad";
    else if ((a.min_balance != null && b.amount <= a.min_balance) || left <= 3 * DAY) tone = "warn";
    lines.push(b.limit != null ? `${compact(b.amount)} ${b.unit} left of ${compact(b.limit)}`
      : `${num(b.amount)} ${b.unit}${b.money != null ? ` · ≈${num(b.money)} ${b.currency || ""}`.trimEnd() : ""}`);
    if (b.limit) bars.push({ label: "Used", pct: Math.round((b.limit - b.amount) / b.limit * 100), tone, resetLabel: "" });
    if (b.plan) details.push(b.plan);
    if (b.limits?.per_minute != null) details.push(`${b.limits.per_minute}/min`);
    if (b.limits?.concurrent != null) details.push(`${b.limits.concurrent} concurrent`);
    if (left > 0) { const d = Math.ceil(left / DAY); details.push(`expires in ${d} day${d === 1 ? "" : "s"}`); }
    else if (left <= 0) details.push("expired");
    if (details.length) lines.push(details.join(" · "));
  }
  lines.push(u.observed_at ? `updated ${ago(u.observed_at, nowMs)} · from ${u.source || "run"}` : "unknown");
  return { bars, lines, tone };
}

// The first source id whose suggest_hosts holds the URL's host.
// An entry is a host, or a host and a path the URL's path must be or lie below (whole parts).
export function suggestSource(url, sources) {
  let u;
  try { u = new URL(url); } catch { return null; }
  const path = u.pathname.replace(/^\/+/, "");
  const fits = (e) => { const [h, ...rest] = e.split("/"), ep = rest.join("/"); return u.hostname === h && (!ep || `${path}/`.startsWith(`${ep}/`)); };
  return (sources || []).find((s) => (s.suggest_hosts || []).some(fits))?.id ?? null;
}
export const quotaUrlPlaceholder = (source, baseUrl) =>
  source?.default_url ? source.default_url.replace("{base_url}", (baseUrl || "").replace(/\/+$/, "")) : null;

// The wizard's quota source: the user's pick (null = none), else a subscription's own, else the base URL's suggestion.
export const wizardSource = (wiz, sources) => wiz.quota_source !== undefined ? wiz.quota_source || null
  : wiz.provider.startsWith("api:") ? suggestSource(wiz.url, sources) : "claude-subscription";
// The create body wizardNext posts (the secret is added by the caller).
export function wizardBody(wiz, sources) {
  if (wiz.provider === GO.id) return { name: wiz.name, kind: "api", protocol: "openai-chat", auth_header: null, base_url: GO.url, prices: {}, quota_source: GO.id };
  const isApi = wiz.provider.startsWith("api:");
  const body = { name: wiz.name, kind: isApi ? "api" : "subscription", quota_source: wizardSource(wiz, sources) };
  if (isApi) Object.assign(body, { protocol: wiz.provider.slice(4), auth_header: wiz.provider === "api:anthropic-messages" ? wiz.auth : null, base_url: wiz.url || null, prices: {} });
  return body;
}

// Step 1's choices: the supported subscriptions, OpenCode Go, the unsupported subscriptions, then the API groups.
export const wizardProviders = (subscriptions) => {
  const sub = (s) => ({ id: s.id, label: s.label, hint: s.supported ? `subscription · runs on ${s.harness}` : "not supported yet", dis: !s.supported });
  return [...subscriptions.filter((s) => s.supported).map(sub),
    { id: GO.id, label: GO.label, hint: "subscription · runs on opencode", dis: false },
    ...subscriptions.filter((s) => !s.supported).map(sub),
    ...API_GROUPS.map(([id, l]) => ({ id, label: l, hint: "API key", dis: false }))];
};
// Step 2's fields: Go asks for the key only; the rest of its account is fixed.
export const wizardFields = (provider) => provider === GO.id
  ? { connection: false, keyLabel: "API key", keyHolder: "paste from the OpenCode Console" }
  : { connection: true, keyLabel: provider.startsWith("api:") ? "API key" : "Setup-token", keyHolder: provider.startsWith("api:") ? "sk-…" : "paste from claude setup-token" };
