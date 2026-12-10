import test from "node:test";
import assert from "node:assert/strict";
import { profileColumns, levelBadge, groupProfiles, groupWarning, costLabel, accountStatus, usageBar, pinOptions, subscriptionOptions, pinState, modelOptions, validateAccount, PRESETS, historyList, PICK_MODES, KEYS, squadHelp, REFRESH_PRESETS, stepper, refreshSeg, accountsByProvider, accountChips, deleteCheck, tabCounts, moveNeighbour, thresholdSlider, harnessOptions, wizStep3Requests, wizStep3Models, TAB_PANEL_ID, TABS, DIALOGS } from "../../scripts/omi_board/web/settings.js";

const NOW = Date.parse("2026-12-07T10:00:00Z");
const acct = (o = {}) => ({ name: "a", kind: "subscription", protocol: null, enabled: true, has_secret: true, resting_until: null, models: ["sonnet"], ...o });

test("accountStatus", () => {
  assert.match(accountStatus(acct({ resting_until: "2026-12-07T12:30:00Z" }), NOW).label, /\d\d:\d\d/);
  assert.equal(accountStatus(acct({ resting_until: "2026-12-07T12:30:00Z" }), NOW).tone, "warn");
  assert.equal(accountStatus(acct({ resting_until: "2026-12-07T09:00:00Z" }), NOW).label, "ready");
  assert.equal(accountStatus(acct({ has_secret: false }), NOW).label, "key missing");
  assert.equal(accountStatus(acct({ enabled: false }), NOW).label, "off");
});

test("usageBar", () => {
  const reset = "2026-12-07T12:00:00Z";
  const warn = usageBar({ utilization: 0.85, resets_at: reset, status: "allowed" }, NOW);
  assert.equal(warn.pct, 85); assert.equal(warn.tone, "warn"); assert.match(warn.resetLabel, /\d\d:\d\d/);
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

const prof = (o = {}) => ({ name: "p", role: "engineer", level: "medium", position: 1, account: null, ...o });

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

test("historyList keeps the newest 20, escapes, and has an empty state", () => {
  const now = Date.parse("2026-12-09T10:00:00Z");
  const h = (i) => ({ at: "2026-12-09T09:50:00Z", actor: "web", entity: "setting", name: `k${i}`, field: "value", old: "1", new: "<2>" });
  const html = historyList(Array.from({ length: 25 }, (_, i) => h(i)), now);
  assert.equal((html.match(/<li/g) || []).length, 20);
  assert.match(html, /class="who">web</);
  assert.match(html, /10 min ago/);
  assert.match(html, /&lt;2&gt;/);
  assert.match(historyList([], now), /No changes yet/);
});

test("PICK_MODES", () => {
  assert.deepEqual(PICK_MODES.map((m) => m[0]), ["priority", "least_used", "round_robin"]);
  assert.ok(PICK_MODES.every((m) => m[1] && m[2]));
});

test("KEYS: stepper rows with bounds, gate_slots right after max_parallel", () => {
  const keys = KEYS.map(([k]) => k);
  assert.deepEqual(keys, ["max_parallel", "gate_slots", "max_attempts"]);
  assert.deepEqual(KEYS[1], ["gate_slots", "Gate slots", "Gates (tests, omi-check) that run at the same time, 1 to 8.", 1, 8]);
});

test("squadHelp follows the value", () => {
  assert.match(squadHelp("quota_threshold", { quota_threshold: 90 }), /passes 90%/);
  assert.equal(squadHelp("quota_threshold", { quota_threshold: 100 }), "Off: subscriptions are used up to their limit.");
  assert.equal(squadHelp("quota_refresh_minutes", { quota_refresh_minutes: 0 }), "Off: quota updates only from runs and the ⟳ button.");
  assert.match(squadHelp("quota_refresh_minutes", { quota_refresh_minutes: 10 }), /every 10 min/);
  for (const m of PICK_MODES) assert.equal(squadHelp("account_pick", { account_pick: m[0] }), m[2]);
});

test("stepper disables a button at its bound", () => {
  const lo = stepper("gate_slots", 1, 1, 8), hi = stepper("gate_slots", 8, 1, 8), mid = stepper("gate_slots", 4, 1, 8);
  assert.match(lo, /data-d="-1"[^>]*disabled/); assert.doesNotMatch(lo, /data-d="1"[^>]*disabled/);
  assert.match(hi, /data-d="1"[^>]*disabled/); assert.doesNotMatch(hi, /data-d="-1"[^>]*disabled/);
  assert.doesNotMatch(mid, /disabled/);
  assert.match(stepper("max_attempts", 1, 1, null), /data-d="-1"[^>]*disabled/);
});

test("refresh segments: presets, and a stored odd value as an extra selected one", () => {
  assert.deepEqual(REFRESH_PRESETS, [0, 5, 10, 30, 60]);
  const std = refreshSeg(10);
  assert.equal((std.match(/<button/g) || []).length, 5); assert.equal((std.match(/aria-pressed="true"/g) || []).length, 1);
  const odd = refreshSeg(15);
  assert.equal((odd.match(/<button/g) || []).length, 6);
  assert.match(odd, /data-refresh="15" aria-pressed="true"/); assert.match(odd, /15 min/);
});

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

test("levelBadge: plain badge for low, level class for medium and high", () => {
  assert.match(levelBadge("low"), /class="badge">low</);
  assert.match(levelBadge("medium"), /class="badge medium">medium</);
  assert.match(levelBadge("high"), /class="badge high">high</);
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

test("threshold slider shows a stored 92", () => {
  const html = thresholdSlider(92);
  assert.match(html, /min="1"/);
  assert.match(html, /step="1"/);
  assert.match(html, /value="92"/);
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
test("profile dialog ids do not collide with tab panel ids", () => {
  const panelIds = TABS.map(([id]) => TAB_PANEL_ID(id));
  const dialogIds = [...DIALOGS.matchAll(/id="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(dialogIds.length > 0);
  for (const id of dialogIds) assert.ok(!panelIds.includes(id), `dialog id ${id} collides with a tab panel id`);
  assert.equal(new Set(dialogIds).size, dialogIds.length, "dialog ids are unique");
});

test("wizStep3Requests sends the models, then enables a connection created off", () => {
  assert.deepEqual(wizStep3Requests("my sub", ["a", "b"], ["b", "c"], false), [
    ["PUT", "/api/settings/account/my%20sub/models", { add: ["a"], remove: ["c"] }],
    ["PUT", "/api/settings/account/my%20sub", { enabled: true }]]);
  assert.deepEqual(wizStep3Requests("s", ["a"], ["a"], true), []);
  assert.deepEqual(wizStep3Requests("s", ["a"], ["a"], false), [["PUT", "/api/settings/account/s", { enabled: true }]]);
  assert.deepEqual(wizStep3Requests("s", [], [], false), []);
});
