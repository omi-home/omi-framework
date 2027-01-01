import test from "node:test";
import assert from "node:assert/strict";
import { profileColumns, groupProfiles, groupWarning, costLabel, accountStatus, usageBar, timeLeft, pinOptions, harnessOptions, subscriptionOptions, pinState, modelOptions, validateAccount, PRESETS, accountsByProvider, accountChips, deleteCheck, tabCounts, moveNeighbour, wizStep3Requests, wizStep3Models, quotaView, suggestSource, quotaUrlPlaceholder, wizardBody, wizardProviders, wizardFields, GO, isGo, tickState } from "../../../../scripts/omi_board/web/settings/model/settings_model.js";
import * as M from "../../../../scripts/omi_board/web/settings/model/settings_model.js";

const NOW = Date.parse("2026-12-07T10:00:00Z");
const acct = (o = {}) => ({ name: "a", kind: "subscription", protocol: null, enabled: true, has_secret: true, resting_until: null, models: ["sonnet"], ...o });

const prof = (o = {}) => ({ name: "p", role: "engineer", level: "medium", position: 1, account: null, ...o });
const SUBS = [
  { id: "claude-subscription", label: "Claude Pro / Max", harness: "claudecode", supported: true },
  { id: "chatgpt-subscription", label: "ChatGPT Plus / Pro", harness: "codex", supported: false },
  { id: "google-ai-pro", label: "Google AI Pro", harness: "gemini-cli", supported: false },
  { id: "glm-coding-plan", label: "GLM Coding Plan", harness: "claudecode", supported: false },
  { id: "kimi-subscription", label: "Kimi", harness: "claudecode", supported: false }];
const HARN = { claudecode: { accounts: ["claude-subscription", "api:anthropic-messages"] } };
const api = (name, protocol) => acct({ name, kind: "api", protocol, provider: `api:${protocol}` });
const sub = (name, o = {}) => acct({ name, provider: "claude-subscription", ...o });
const dataOf = (o = {}) => ({ accounts: [sub("sub-main"), sub("sub-backup")], profiles: [], harnesses: HARN, subscriptions: SUBS, ...o });

test("accountStatus", () => {
  assert.match(accountStatus(acct({ resting_until: "2026-12-07T12:30:00Z" }), NOW).label, /\d\d:\d\d/);
  assert.equal(accountStatus(acct({ resting_until: "2026-12-07T12:30:00Z" }), NOW).tone, "warn");
  assert.equal(accountStatus(acct({ resting_until: "2026-12-07T09:00:00Z" }), NOW).label, "ready");
  assert.equal(accountStatus(acct({ has_secret: false }), NOW).label, "key missing");
  assert.equal(accountStatus(acct({ enabled: false }), NOW).label, "off");
});

test("a reset days away shows its date, a reset within a day shows only HH:MM", () => {
  const DAY = 86400e3;
  const hhmm = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const sample = (ms) => ({ utilization: 0.85, resets_at: new Date(ms).toISOString(), status: "allowed" });
  const at = (ms) => new Date(ms);

  const three = at(NOW + 21 * DAY);
  const monthDay = `${three.toLocaleDateString("en", { month: "short" })} ${three.getDate()} ${hhmm(three)}`;
  assert.equal(accountStatus(acct({ resting_until: three.toISOString() }), NOW).label, `resting until ${monthDay}`);
  assert.equal(usageBar(sample(three.getTime()), NOW).resetLabel, monthDay);

  const two = at(NOW + 2 * DAY);
  const weekHm = `${two.toLocaleDateString("en", { weekday: "short" })} ${hhmm(two)}`;
  assert.equal(accountStatus(acct({ resting_until: two.toISOString() }), NOW).label, `resting until ${weekHm}`);
  assert.equal(usageBar(sample(two.getTime()), NOW).resetLabel, weekHm);

  const soon = at(NOW + 3600e3);
  assert.equal(accountStatus(acct({ resting_until: soon.toISOString() }), NOW).label, `resting until ${hhmm(soon)}`);
  assert.equal(usageBar(sample(soon.getTime()), NOW).resetLabel, hhmm(soon));
});

test("timeLeft", () => {
  const cases = [
    [40e3, "1m"],
    [59 * 60e3 + 30e3, "59m"],
    [28 * 60e3, "28m"],
    [2 * 3600e3 + 28 * 60e3, "2h 28m"],
    [3 * 3600e3, "3h 0m"],
    [3 * 86400e3 + 20 * 3600e3 + 10 * 60e3, "3d 20h"],
    [30 * 86400e3 + 22 * 3600e3, "30d 22h"],
  ];
  for (const [ms, want] of cases) assert.equal(timeLeft(NOW + ms, NOW), want);
});

test("usageBar", () => {
  const reset = "2026-12-07T12:00:00Z";
  const warn = usageBar({ utilization: 0.85, resets_at: reset, status: "allowed" }, NOW);
  assert.equal(warn.pct, 85); assert.equal(warn.tone, "warn"); assert.match(warn.resetLabel, /\d\d:\d\d/);
  assert.equal(warn.left, "2h 0m");
  assert.equal(usageBar({ utilization: 0.2, resets_at: reset, status: "allowed" }, NOW).tone, "ok");
  assert.equal(usageBar({ utilization: 0.5, resets_at: reset, status: "rate_limited" }, NOW).tone, "bad");
  assert.equal(usageBar({ utilization: 0.5, resets_at: "2026-12-07T09:00:00Z", status: "allowed" }, NOW), null);
  assert.equal(usageBar(null, NOW), null);
  assert.equal(usageBar({ utilization: null, resets_at: reset, status: "allowed" }, NOW), null);
});

test("pinOptions hides accounts the harness cannot run", () => {
  const accounts = [acct({ name: "sub" }), acct({ name: "ds", kind: "api", protocol: "anthropic-messages" }),
    acct({ name: "oa", kind: "api", protocol: "openai-chat" })];
  const values = pinOptions(accounts, "claudecode", { claudecode: { accounts: ["claude-subscription", "api:anthropic-messages"] } }).map((o) => o.value);
  assert.deepEqual(values, ["", "sub", "ds"]);
  assert.deepEqual(pinOptions(accounts, "claudecode", { claudecode: { accounts: ["claude-subscription"] } }).map((o) => o.value), ["", "sub"]);
});

test("harnessOptions lists installed harnesses with labels", () => {
  const hs = { claudecode: { accounts: ["claude-subscription"] }, opencode: { accounts: ["api:openai-chat"] } };
  assert.deepEqual(harnessOptions(hs), [{ value: "claudecode", label: "Claude Code" }, { value: "opencode", label: "OpenCode" }]);
});

test("pinOptions offers no failover for a harness without a subscription", () => {
  const accounts = [acct({ name: "sub" }), acct({ name: "oa", kind: "api", protocol: "openai-chat" })];
  const values = pinOptions(accounts, "opencode", { opencode: { accounts: ["api:openai-chat"] } }).map((o) => o.value);
  assert.deepEqual(values, ["oa"]);
});

test("subscriptionOptions disables unsupported types", () => {
  assert.deepEqual(subscriptionOptions([{ id: "claude-subscription", label: "Claude Pro / Max", supported: true, models: ["sonnet"] },
    { id: "chatgpt-subscription", label: "ChatGPT Plus / Pro", supported: false, models: [] }]),
  [{ value: "claude-subscription", label: "Claude Pro / Max", disabled: false },
    { value: "chatgpt-subscription", label: "ChatGPT Plus / Pro · not supported yet", disabled: true }]);
});

test("modelOptions", () => {
  const a = acct({ name: "A", models: ["sonnet", "opus"] }), b = acct({ name: "B", models: ["sonnet"] });
  assert.deepEqual(modelOptions(null, [a, b]), ["sonnet"]);
  assert.deepEqual(modelOptions(null, [a, { ...b, enabled: false }]), ["sonnet", "opus"]);
  assert.deepEqual(modelOptions(a, [a, b]), ["sonnet", "opus"]);
  assert.deepEqual(modelOptions(null, []), []);
});

test("validateAccount", () => {
  assert.match(validateAccount({ kind: "api", protocol: "openai-chat", name: "x" }), /base URL/);
  assert.equal(validateAccount({ kind: "api", protocol: "anthropic-messages", auth_header: "x-api-key", name: "x" }), null);
  assert.match(validateAccount({ kind: "subscription", name: " " }), /Name/);
  assert.equal(validateAccount({ kind: "subscription", name: "x" }), null);
});

test("PRESETS", () => {
  assert.equal(PRESETS.DeepSeek.url, "https://api.deepseek.com/anthropic");
  assert.equal(PRESETS.Anthropic.auth, "x-api-key");
  assert.equal(PRESETS.Custom, null);
  for (const [name, p] of Object.entries(PRESETS)) if (p) { assert.ok(!("models" in p) && !("fast" in p), name); assert.deepEqual(Object.keys(p).sort(), ["auth", "protocol", "url"], name); }
});

test("pinState", () => {
  const accts = [acct({ name: "on" }), acct({ name: "off", enabled: false })];
  assert.equal(pinState({ account: "on" }, accts), "ok");
  assert.equal(pinState({ account: "off" }, accts), "off");
  assert.equal(pinState({ account: null }, accts), "none");
});


test("groupProfiles orders levels and reports missing roles", () => {
  const g = groupProfiles([
    prof({ name: "lo", level: "low" }),
    prof({ name: "r", role: "reviewer", level: "high" }),
    prof({ name: "b", position: 2 }), prof({ name: "a", position: 1 }),
    prof({ name: "rv", role: "reviewer" }),
  ]);
  assert.deepEqual(g.map((x) => x.level), ["high", "medium", "low"]);
  assert.deepEqual(g[0].missing, ["engineer", "quality-control-engineer"]);
  assert.deepEqual(g[1].profiles.map((p) => p.name), ["a", "b", "rv"]);
  assert.deepEqual(g[1].missing, []);
  assert.deepEqual(g[2].missing, []);   // a low group needs no reviewer: low risk tasks are not reviewed
});

test("groupWarning: a missing reviewer warns at medium and high only, a missing engineer at every level", () => {
  const g = groupProfiles([prof({ name: "e", role: "engineer", level: "high" }),
    prof({ name: "e2", role: "engineer", level: "medium" }), prof({ name: "e3", role: "engineer", level: "low" })]);
  assert.equal(groupWarning(g[0]), "no reviewer: high-risk tasks cannot be reviewed; no quality-control-engineer: releases cannot be accepted");
  assert.equal(groupWarning(g[1]), "no reviewer: medium-risk tasks cannot be reviewed");
  assert.equal(groupWarning(g[2]), "");
  assert.equal(groupWarning(groupProfiles([])[2]), "no engineer: plans with low tasks will not start");
});

test("groupProfiles reports missing quality-control-engineer only at high", () => {
  const groups = groupProfiles([prof({ name: "e", level: "high" }), prof({ name: "r", role: "reviewer", level: "high" }),
    prof({ name: "em", level: "medium" }), prof({ name: "rm", role: "reviewer", level: "medium" }),
    prof({ name: "el", level: "low" })]);
  assert.ok(groups[0].missing.includes("quality-control-engineer"));
  assert.ok(!groups[1].missing.includes("quality-control-engineer"));
  assert.ok(!groups[2].missing.includes("quality-control-engineer"));
  assert.equal(groupWarning(groups[0]), "no quality-control-engineer: releases cannot be accepted");
});

test("groupWarning reports missing engineer, reviewer and quality-control-engineer", () => {
  const high = groupProfiles([prof({ name: "r", role: "reviewer", level: "high" })])[0];
  assert.equal(groupWarning(high), "no engineer: plans with high tasks will not start; no quality-control-engineer: releases cannot be accepted");
});

test("costLabel", () => {
  const accounts = [acct({ name: "sub" }),
    acct({ name: "ds", kind: "api", prices: { input: 0.27, output: 1.1 } }),
    acct({ name: "nop", kind: "api", prices: {} })];
  assert.equal(costLabel(prof(), accounts), "subscription");
  assert.equal(costLabel(prof({ account: "sub" }), accounts), "subscription");
  assert.equal(costLabel(prof({ account: "ds" }), accounts), "$0.27 / $1.1 per M");
  assert.equal(costLabel(prof({ account: "nop" }), accounts), "price unknown");
});

test("deleteCheck blocks an account a profile pins", () => {
  const d = dataOf({ profiles: [prof({ name: "engineer-deep", account: "sub-main" })] });
  const c = deleteCheck("account", "sub-main", d);
  assert.equal(c.blocked, true);
  assert.equal(c.title, "Cannot delete account sub-main yet");
  assert.ok(c.lines.some((l) => l.includes("engineer-deep")));
});

test("deleteCheck warns when the last usable subscription goes", () => {
  const d = dataOf({ accounts: [sub("sub-main", { enabled: false }), sub("sub-backup")] });
  const c = deleteCheck("account", "sub-backup", d);
  assert.equal(c.blocked, false);
  assert.equal(c.title, "Delete account sub-backup?");
  assert.ok(c.lines.includes("No subscription will be left: the squad stops with quota."));
  assert.ok(!deleteCheck("account", "sub-backup", dataOf()).lines.some((l) => l.includes("No subscription will be left")));
});

test("deleteCheck warns on the last engineer of a level, not on the last low reviewer", () => {
  const d = dataOf({ profiles: [prof({ name: "engineer-low", level: "low" }), prof({ name: "rev-low", role: "reviewer", level: "low" })] });
  const e = deleteCheck("profile", "engineer-low", d);
  assert.equal(e.blocked, false);
  assert.ok(e.lines.some((l) => l.includes("plans with low tasks will not start")));
  assert.ok(!deleteCheck("profile", "rev-low", d).lines.some((l) => l.includes("cannot be reviewed")));
  const m = dataOf({ profiles: [prof({ name: "rev-m", role: "reviewer" })] });
  assert.ok(deleteCheck("profile", "rev-m", m).lines.some((l) => l.includes("medium-risk tasks cannot be reviewed")));
});

test("accountsByProvider groups subscriptions, then API by protocol, with runnable", () => {
  const accounts = [sub("s1", { priority: 2 }), sub("s0", { priority: 1 }), api("ds", "anthropic-messages"), api("oa1", "openai-chat"), api("oa2", "openai-chat")];
  const g = accountsByProvider(accounts, SUBS, HARN);
  assert.deepEqual(g.map((x) => x.provider), ["claude-subscription", "api:anthropic-messages", "api:openai-chat"]);
  assert.deepEqual(g.map((x) => x.label), ["Claude Pro / Max", "Anthropic-compatible API", "OpenAI-compatible API"]);
  assert.deepEqual(g[0].accounts.map((a) => a.name), ["s0", "s1"]);
  assert.deepEqual(g.map((x) => x.runnable), [true, true, false]);
  assert.deepEqual(g[2].accounts.map((a) => a.name), ["oa1", "oa2"]);
});

test("accountsByProvider has no warning once a harness runs the OpenAI-compatible API", () => {
  const harn = { ...HARN, opencode: { accounts: ["api:openai-chat"] } };
  const g = accountsByProvider([api("oa1", "openai-chat")], SUBS, harn);
  assert.equal(g.find((x) => x.provider === "api:openai-chat").runnable, true);
});

test("tabCounts counts every registry entry", () => {
  const d = dataOf({ profiles: [prof(), prof({ name: "q" })] });
  assert.deepEqual(tabCounts(d), { providers: 7, accounts: 2, harnesses: 4, profiles: 2 });
});

test("openai-responses account gets a group", () => {
  const d = dataOf({ accounts: [sub("s1"), api("ds", "anthropic-messages"), api("direct", "openai-responses"), api("g", "google")] });
  const g = accountsByProvider(d.accounts, SUBS, HARN);
  const r = g.find((x) => x.provider === "api:openai-responses");
  assert.deepEqual(r.accounts.map((a) => a.name), ["direct"]);
  assert.ok(g.find((x) => x.provider === "api:google"));
  assert.equal(tabCounts(d).accounts, g.reduce((n, x) => n + x.accounts.length, 0));
  assert.deepEqual(g.slice(0, 2).map((x) => x.provider), ["claude-subscription", "api:anthropic-messages"]);
});

test("accountChips: resting subscription", () => {
  const a = sub("s2", { priority: 2, resting_until: "2026-12-07T12:30:00Z" });
  const c = accountChips(a, dataOf({ accounts: [a] }), NOW);
  assert.ok(c.some((x) => /^resting until \d\d:\d\d$/.test(x.label)));
  assert.ok(c.some((x) => x.label === "priority 2"));
  assert.ok(!c.some((x) => x.label === "no harness"));
});

test("accountChips: API account with balance and pinned profiles", () => {
  const a = { ...api("hy", "anthropic-messages"), balance: { label: "$18.40" } };
  const d = dataOf({ accounts: [a], profiles: [prof({ name: "p1", account: "hy" }), prof({ name: "p2", account: "hy" })] });
  const labels = accountChips(a, d, NOW).map((x) => x.label);
  assert.ok(labels.includes("balance $18.40"));
  assert.ok(labels.includes("2 pinned profiles"));
  assert.ok(!labels.some((l) => l.startsWith("priority")));
});

test("accountChips: no harness runs the provider", () => {
  const a = api("direct", "openai-responses");
  const c = accountChips(a, dataOf({ accounts: [a] }), NOW);
  assert.ok(c.some((x) => x.label === "no harness" && x.tone === "warn"));
});

test("deleteCheck warns when the last subscription with a token goes", () => {
  const d = dataOf({ accounts: [sub("A"), sub("B", { has_secret: false })] });
  assert.ok(deleteCheck("account", "A", d).lines.some((l) => l.includes("No subscription will be left")));
});

test("profileColumns: low, medium, high; a profile on a disabled account goes to off", () => {
  const accs = [sub("sub-main"), { ...sub("sub-off"), enabled: false }];
  const ps = [prof({ name: "m2", level: "medium", position: 2 }), prof({ name: "m1", level: "medium", position: 1 }),
    prof({ name: "m-off", level: "medium", position: 0, account: "sub-off" }), prof({ name: "h1", level: "high", account: "sub-main" })];
  const cols = profileColumns(ps, accs);
  assert.deepEqual(cols.map((c) => c.level), ["low", "medium", "high"]);
  assert.deepEqual(cols[0], { level: "low", on: [], off: [] });
  assert.deepEqual(cols[1].on.map((p) => p.name), ["m1", "m2"]);
  assert.deepEqual(cols[1].off.map((p) => p.name), ["m-off"]);
  assert.deepEqual(cols[2].on.map((p) => p.name), ["h1"]);
});

test("profileColumns: a disabled profile goes to off though its account is on", () => {
  const cols = profileColumns([prof({ name: "a", account: "sub-main", enabled: false }), prof({ name: "b", enabled: true })], [sub("sub-main")]);
  assert.deepEqual(cols[1].off.map((p) => p.name), ["a"]);
  assert.deepEqual(cols[1].on.map((p) => p.name), ["b"]);
});

test("groupWarning: a level whose only reviewer is off is missing a reviewer", () => {
  const g = groupProfiles([prof({ name: "e", level: "high" }), prof({ name: "r", role: "reviewer", level: "high", enabled: false })]);
  assert.equal(groupWarning(g[0]), "no reviewer: high-risk tasks cannot be reviewed; no quality-control-engineer: releases cannot be accepted");
});


test("moveNeighbour skips an off profile", () => {
  const ps = [prof({ name: "A", position: 1 }), prof({ name: "B", position: 2, enabled: false }), prof({ name: "C", position: 3 })];
  const c = ps[2];
  assert.equal(moveNeighbour(ps, [], c, -1).name, "A");
  assert.equal(moveNeighbour(ps, [], c, -1).position, 1);
  assert.equal(moveNeighbour(ps, [], ps[0], -1), undefined);
});

test("groupProfiles: a reviewer pinned to a disabled account is missing", () => {
  const g = groupProfiles([prof({ name: "e", level: "medium" }), prof({ name: "r", role: "reviewer", level: "medium", account: "sub-off" })],
    [{ ...sub("sub-off"), enabled: false }]);
  assert.deepEqual(g[1].missing, ["reviewer"]);
});

test("wizStep3Models: a subscription keeps the models the enabled unpinned profiles run", () => {
  const profiles = [{ name: "engineer", account: null, enabled: true, model: "sonnet" },
    { name: "off", account: null, enabled: false, model: "opus" }, { name: "pinned", account: "A", enabled: true, model: "haiku" }];
  assert.deepEqual(wizStep3Models([], profiles, false, ["claude-sonnet-5-5"]), ["sonnet", "claude-sonnet-5-5"]);
  assert.deepEqual(wizStep3Models([], profiles, true, ["x"]), ["x"]);
});

// The profile dialog's controls are looked up by id; a dialog id that equals a tab panel's
// id (`#p-acc`) makes `$("#p-acc")` return the hidden Accounts panel, so fillPins writes the
// options into the panel and the real Account select stays empty (does not open).

test("wizStep3Requests sends the models, then enables a connection created off", () => {
  assert.deepEqual(wizStep3Requests("my sub", ["a", "b"], ["b", "c"], false), [
    ["PUT", "/api/settings/account/my%20sub/models", { add: ["a"], remove: ["c"] }],
    ["PUT", "/api/settings/account/my%20sub", { enabled: true }]]);
  assert.deepEqual(wizStep3Requests("s", ["a"], ["a"], true), []);
  assert.deepEqual(wizStep3Requests("s", ["a"], ["a"], false), [["PUT", "/api/settings/account/s", { enabled: true }]]);
  assert.deepEqual(wizStep3Requests("s", [], [], false), []);
});

const SOURCES = [
  { id: "claude-subscription", kind: "subscription", shape: "windows", suggest_hosts: [], default_url: null },
  { id: "revid-account", kind: "api", shape: "balance", suggest_hosts: ["revidapi.com"], default_url: "{base_url}/account" },
  { id: "huyide-key-usage", kind: "api", shape: "balance", suggest_hosts: ["gateway.huyide.pro"], default_url: "https://www.huyide.pro/api/key-usage" },
];
const DAYS = (n) => new Date(NOW + n * 86400e3).toISOString();
const huy = (o = {}, b = {}) => acct({ kind: "api", quota_source: "huyide-key-usage", min_balance: null, ...o,
  usage: { observed_at: "2026-12-07T09:58:00Z", source: "read", balance: { shape: "balance", amount: 58675905, unit: "tokens", limit: 100000000, money: null, plan: "api_token", limits: null, expires_at: DAYS(29), ...b } } });

test("quotaView of a HuyIDE balance", () => {
  const v = quotaView(huy(), NOW);
  assert.equal(v.lines[0], "58.7M tokens left of 100M");
  assert.deepEqual(v.bars.map((b) => [b.label, b.pct]), [["Used", 41]]);
  assert.equal(v.tone, "ok");
  assert.equal(v.lines[1], "api_token · expires in 29 days");
  assert.equal(v.lines.at(-1), "updated 2 min ago · from read");
});
test("quotaView tones and accountStatus follow min_balance and expiry", () => {
  const low = huy({ min_balance: 60000000 });
  assert.equal(quotaView(low, NOW).tone, "warn");
  assert.equal(accountStatus(low, NOW).label, "low balance");
  const gone = huy({}, { expires_at: DAYS(-1) });
  assert.equal(quotaView(gone, NOW).tone, "bad");
  assert.deepEqual(accountStatus(gone, NOW), { label: "expired", tone: "bad" });
  assert.equal(quotaView(huy({}, { expires_at: DAYS(2) }), NOW).tone, "warn");
  assert.equal(quotaView(huy({}, { amount: 0 }), NOW).tone, "bad");
});
test("quotaView of a revid balance has no bar", () => {
  const a = huy({ quota_source: "revid-account" }, { amount: 1494.8096, unit: "credits", limit: null, money: 83410, currency: "VND", plan: "basic", limits: { per_minute: 6, concurrent: 2 }, expires_at: null });
  const v = quotaView(a, NOW);
  assert.equal(v.lines[0], "1,494.8 credits · ≈83,410 VND");
  assert.equal(v.lines[1], "basic · 6/min · 2 concurrent");
  assert.deepEqual(v.bars, []);
});
test("quotaView windows", () => {
  const w = { utilization: 0.5, resets_at: "2026-12-07T10:30:00Z", status: "allowed" };
  const a = acct({ quota_source: "huyide-key-usage", usage: { observed_at: "2026-12-07T09:58:00Z", hourly: w } });
  assert.deepEqual(quotaView(a, NOW).bars.map((b) => [b.label, b.pct]), [["1h", 50]]);
  const s = acct({ quota_source: "claude-subscription", usage: { observed_at: "2026-12-07T09:58:00Z", five_hour: w, seven_day: { ...w, utilization: 0.85 } } });
  assert.deepEqual(quotaView(s, NOW).bars.map((b) => [b.label, b.pct, b.tone]), [["5h", 50, "ok"], ["Week", 85, "warn"]]);
  assert.equal(quotaView(acct({ quota_source: "claude-subscription", usage: {} }), NOW).lines.at(-1), "unknown");
  assert.equal(quotaView(acct({ quota_source: null }), NOW), null);
});
test("suggestSource, quotaUrlPlaceholder, wizardBody", () => {
  assert.equal(suggestSource("https://gateway.huyide.pro/v1", SOURCES), "huyide-key-usage");
  assert.equal(suggestSource("https://example.com/v1", SOURCES), null);
  assert.equal(suggestSource("", SOURCES), null);
  assert.equal(quotaUrlPlaceholder(SOURCES[1], "https://revidapi.com/v1"), "https://revidapi.com/v1/account");
  assert.equal(quotaUrlPlaceholder(SOURCES[0], "x"), null);
  assert.equal(wizardBody({ provider: "api:openai-chat", name: "huy", url: "https://gateway.huyide.pro/v1" }, SOURCES).quota_source, "huyide-key-usage");
  assert.equal(wizardBody({ provider: "claude-subscription", name: "s" }, SOURCES).quota_source, "claude-subscription");
  assert.equal(wizardBody({ provider: "api:openai-chat", name: "h", url: "https://gateway.huyide.pro/v1", quota_source: null }, SOURCES).quota_source, null);
});

const GO_SOURCES = [{ id: "opencode-go", kind: "api", suggest_hosts: ["opencode.ai/inference/go"] }];
test("suggestSource reads a host with a path by whole parts", () => {
  assert.equal(suggestSource(GO.url, GO_SOURCES), "opencode-go");
  assert.equal(suggestSource("https://opencode.ai/inference/go", GO_SOURCES), "opencode-go");
  assert.equal(suggestSource("https://opencode.ai/inference/gopher", GO_SOURCES), null);
  assert.equal(suggestSource("https://opencode.ai/inference/openai/v1", GO_SOURCES), null);
});
test("wizardBody of OpenCode Go", () => {
  assert.deepEqual(wizardBody({ provider: "opencode-go", name: "go1", url: "ignored" }, SOURCES),
    { name: "go1", kind: "api", protocol: "openai-chat", auth_header: null, base_url: GO.url, prices: {}, quota_source: "opencode-go" });
  assert.equal(wizardBody({ provider: "api:openai-chat", name: "o", url: "https://x.example/v1" }, SOURCES).base_url, "https://x.example/v1");
});
test("wizard step 1 lists OpenCode Go after the subscriptions, step 2 asks for the key only", () => {
  const list = wizardProviders([{ id: "codex-subscription", label: "Codex", supported: false, harness: "codex" },
    { id: "claude-subscription", label: "Claude", supported: true, harness: "claudecode" }]);
  assert.deepEqual(list.map((o) => o.id), ["claude-subscription", "opencode-go", "codex-subscription", "api:anthropic-messages", "api:openai-chat"]);
  assert.equal(list[1].label, "OpenCode Go");
  assert.equal(list[1].hint, "subscription · runs on opencode");
  assert.deepEqual(wizardFields("opencode-go"), { connection: false, keyLabel: "API key", keyHolder: "paste from the OpenCode Console" });
  assert.equal(wizardFields("api:openai-chat").connection, true);
});
test("costLabel of a Go account is subscription", () => {
  const accounts = [acct({ name: "go", kind: "api", base_url: GO.url + "/", prices: {} }), acct({ name: "huy", kind: "api", base_url: "https://gateway.huyide.pro/v1", prices: {} })];
  assert.equal(isGo(accounts[0]), true);
  assert.equal(costLabel(prof({ account: "go" }), accounts), "subscription");
  assert.equal(costLabel(prof({ account: "huy" }), accounts), "price unknown");
});
test("quotaView shows the monthly window last", () => {
  const w = { utilization: 0.1, resets_at: DAYS(5), status: "allowed" };
  const v = quotaView(acct({ quota_source: "opencode-go", usage: { observed_at: "2026-12-07T09:58:00Z", monthly: w, five_hour: w } }), NOW);
  assert.deepEqual(v.bars.map((b) => b.label), ["5h", "Month"]);
});

test("tickState: none, some and all ticked, and an empty list has no row state", () => {
  const m = (on) => ({ n: "x", on });
  assert.deepEqual(tickState([m(false), m(false)]), { checked: false, mixed: false, text: "0 of 2" });
  assert.deepEqual(tickState([m(true), m(false)]), { checked: false, mixed: true, text: "1 of 2" });
  assert.deepEqual(tickState([m(true), m(true)]), { checked: true, mixed: false, text: "2 of 2" });
  assert.deepEqual(tickState([]), { checked: false, mixed: false, text: "0 of 0" });
});

test("offHoursText capitalises days and puts a space after a comma", () => {
  assert.equal(M.offHoursText("mon-fri 08:00-11:00,13:00-17:00"), "Mon-Fri 08:00-11:00, 13:00-17:00");
  assert.equal(M.offHoursText("daily 22:00-24:00,00:00-06:00; sat 09:00-10:00"), "Daily 22:00-24:00, 00:00-06:00; Sat 09:00-10:00");
  assert.equal(M.offHoursText(null), "");
  assert.equal(M.offHoursText(""), "");
});

test("offUntil names the end only while the profile is on and the stamp is ahead", () => {
  const now = Date.now(), ahead = new Date(now + 3600e3);
  const hm = `${String(ahead.getHours()).padStart(2, "0")}:${String(ahead.getMinutes()).padStart(2, "0")}`;
  const p = (o = {}) => ({ name: "p", enabled: true, off_until: ahead.toISOString(), ...o });
  assert.equal(M.offUntil(p(), now), `off until ${hm}`);
  assert.equal(M.offUntil(p({ off_until: new Date(now - 3600e3).toISOString() }), now), "");
  assert.equal(M.offUntil(p({ off_until: null }), now), "");
  assert.equal(M.offUntil({ name: "p", enabled: true }, now), "");
  assert.equal(M.offUntil(p({ enabled: false }), now), "");
});
