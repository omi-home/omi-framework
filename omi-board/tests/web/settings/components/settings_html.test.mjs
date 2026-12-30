import test from "node:test";
import assert from "node:assert/strict";
import { usageBar } from "../../../../scripts/omi_board/web/settings/model/settings_model.js";
import { allModelsRow, quotaCell, historyList, KEYS, PICK_MODES, REFRESH_PRESETS, stepper, refreshSeg, thresholdSlider, squadHelp, levelBadge, TABS, TAB_PANEL_ID, DIALOGS, accountsPanel, harnessesPanel, providersPanel, squadPanel } from "../../../../scripts/omi_board/web/settings/components/settings_html.js";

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

test("KEYS: stepper rows with bounds, gate_slots right after max_parallel", () => {
  const keys = KEYS.map(([k]) => k);
  assert.deepEqual(keys, ["max_parallel", "gate_slots", "max_attempts"]);
  assert.deepEqual(KEYS[1], ["gate_slots", "Gate slots", "Gates (tests, omi-check) that run at the same time, 1 to 8.", 1, 8]);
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

test("threshold slider shows a stored 92", () => {
  const html = thresholdSlider(92);
  assert.match(html, /min="1"/);
  assert.match(html, /step="1"/);
  assert.match(html, /value="92"/);
});

test("profile dialog ids do not collide with tab panel ids", () => {
  const panelIds = TABS.map(([id]) => TAB_PANEL_ID(id));
  const dialogIds = [...DIALOGS.matchAll(/id="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(dialogIds.length > 0);
  for (const id of dialogIds) assert.ok(!panelIds.includes(id), `dialog id ${id} collides with a tab panel id`);
  assert.equal(new Set(dialogIds).size, dialogIds.length, "dialog ids are unique");
});

test("levelBadge: plain badge for low, level class for medium and high", () => {
  assert.match(levelBadge("low"), /class="badge">low</);
  assert.match(levelBadge("medium"), /class="badge medium">medium</);
  assert.match(levelBadge("high"), /class="badge high">high</);
});

test("PICK_MODES", () => {
  assert.deepEqual(PICK_MODES.map((m) => m[0]), ["priority", "least_used", "round_robin"]);
  assert.ok(PICK_MODES.every((m) => m[1] && m[2]));
});

test("squadHelp follows the value", () => {
  assert.match(squadHelp("quota_threshold", { quota_threshold: 90 }), /passes 90%/);
  assert.equal(squadHelp("quota_threshold", { quota_threshold: 100 }), "Off: subscriptions are used up to their limit.");
  assert.equal(squadHelp("quota_refresh_minutes", { quota_refresh_minutes: 0 }), "Off: quota updates only from runs and the ⟳ button.");
  assert.match(squadHelp("quota_refresh_minutes", { quota_refresh_minutes: 10 }), /every 10 min/);
  for (const m of PICK_MODES) assert.equal(squadHelp("account_pick", { account_pick: m[0] }), m[2]);
});

const NOW2 = Date.parse("2026-12-07T10:00:00Z");
const renderData = {
  accounts: [{ name: "my-consumer", kind: "subscription", provider: "claude-subscription", protocol: null, enabled: true, has_secret: true,
    resting_until: null, models: ["sonnet"], priority: 1, secret_hint: "…ab", prices: {}, usage: {} }],
  profiles: [{ name: "engineer-med", role: "engineer", level: "medium", position: 1, harness: "claudecode", model: "sonnet", effort: "medium", account: null, enabled: true }],
  settings: {}, history: [],
  harnesses: { claudecode: { accounts: ["claude-subscription", "api:anthropic-messages"], efforts: ["low", "medium", "high"] } },
  subscriptions: [{ id: "claude-subscription", label: "Claude Pro / Max", harness: "claudecode", supported: true }],
};
const ctx = { data: renderData, flashName: null };

test("accountsPanel renders one subscription account card", () => {
  const html = accountsPanel(NOW2, ctx);
  assert.match(html, /my-consumer/);
  assert.match(html, /Claude Pro \/ Max/);
  assert.match(html, /data-ea="my-consumer"/);
});

test("an api account with a suggested source says so in its card note", () => {
  const a = { name: "HuyIDE-v2", kind: "api", provider: "api:anthropic-messages", protocol: "anthropic-messages", enabled: true, has_secret: true,
    resting_until: null, models: ["m"], priority: null, secret_hint: "…ab", prices: {}, usage: {}, quota_source: null, suggested_source: "huyide-key-usage" };
  const html = accountsPanel(NOW2, { ...ctx, data: { ...renderData, accounts: [...renderData.accounts, a] } });
  assert.match(html, /no quota source: set huyide-key-usage in Edit/);
  assert.doesNotMatch(accountsPanel(NOW2, ctx), /no quota source: set/);
});

test("harnessesPanel renders the installed claudecode harness", () => {
  const html = harnessesPanel(ctx);
  assert.match(html, /Claude Code/);
  assert.match(html, /installed/);
  assert.match(html, /Claude Pro \/ Max/);
});

test("providersPanel renders with one account", () => {
  const html = providersPanel(ctx);
  assert.match(html, /Claude Pro \/ Max/);
  assert.match(html, /data-add="claude-subscription"/);
});

test("quota window labels say weekly, not 7d", () => {
  const help = squadHelp("quota_threshold", { quota_threshold: 90 });
  assert.match(help, /5h or weekly use/);
  assert.doesNotMatch(help, /7d/);
  const html = providersPanel(ctx);
  assert.match(html, /5h \+ weekly windows/);
  assert.doesNotMatch(html, /7d/);
});

test("account dialog has the quota source, minimum balance and quota URL fields", () => {
  assert.match(DIALOGS, /<label for="a-qsrc">Quota source<\/label><select id="a-qsrc">/);
  assert.match(DIALOGS, /Minimum balance/);
  assert.match(DIALOGS, /<label for="a-qurl">Quota URL<\/label>/);
});

test("squadPanel shows quality_control_docker read-only in Execution", () => {
  // Catches: the setting missing from the page, shown in another section, or given a control that changes it.
  const html = squadPanel({ quality_control_docker: "on" }, ctx);
  const execution = html.slice(html.indexOf('aria-label="Execution"'), html.indexOf('aria-label="Quota and accounts"'));
  const row = execution.split('<div class="row">').find((r) => r.includes("<b>Quality control on host Docker</b>"));
  assert.ok(row, "row in the Execution section");
  assert.ok(row.includes("Gives the quality control agent this machine's Docker, with all it can reach. Change it with <code>squad-config set quality_control_docker on|off</code>."));
  assert.match(row, /<span class="ro">on<\/span>/);
  assert.doesNotMatch(row, /<button|<input|<select/);
});

test("a card row shows the time left and the tooltip holds the exact reset", () => {
  // Catches: a window whose time left is missing from its row, or whose exact reset is not on hover.
  const NOW = Date.parse("2026-12-08T10:00:00Z");
  const sample = { utilization: 0.62, resets_at: "2026-12-08T12:17:00Z", status: "allowed" };
  const bar = usageBar(sample, NOW);
  const html = quotaCell({ name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: "2026-12-08T09:58:00Z", five_hour: sample } }, NOW);
  assert.match(html, /class="qrows"/);
  assert.match(html, new RegExp(`title="62% used, resets ${bar.resetLabel}"`));
  assert.match(html, new RegExp(`<span class="qr">${bar.left}</span>`));
  assert.doesNotMatch(html, /class="rst"/);
});

test("a balance bar shows Used without a reset and keeps its balance line under it", () => {
  const NOW = Date.parse("2026-12-08T10:00:00Z");
  const html = quotaCell({ name: "huy", kind: "api", has_secret: true, enabled: true, quota_source: "huyide-key-usage", usage: { observed_at: "2026-12-08T09:58:00Z", source: "read",
    balance: { amount: 58675905, unit: "tokens", limit: 100000000, plan: "api_token", expires_at: "2027-01-09T00:00:00Z" } } }, NOW);
  assert.match(html, /<span class="ql">Used<\/span>/);
  assert.match(html, /<b class="ok">41%<\/b><span class="qr"><\/span>/);
  assert.doesNotMatch(html, /resets/);
  assert.match(html, /class="used"[^>]*>58\.7M tokens left of 100M</);
});

test("quotaCell drops the updated line and adds the squad's 5h cost", () => {
  const NOW = Date.parse("2026-12-08T10:00:00Z");
  const sample = { utilization: 0.62, resets_at: "2026-12-08T12:17:00Z", status: "allowed" };
  const html = quotaCell({ name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: "2026-12-08T09:58:00Z", source: "read", five_hour: sample, squad: { five_hour: { cost: 4.12 } } } }, NOW);
  assert.doesNotMatch(html, /updated /);
  assert.match(html, /squad \$4\.12 in 5h/);
  const withBalance = quotaCell({ name: "huy", kind: "api", has_secret: true, enabled: true, quota_source: "huyide-key-usage",
    usage: { observed_at: "2026-12-08T09:58:00Z", source: "read", squad: { five_hour: { cost: 1.5 } },
      balance: { amount: 58675905, unit: "tokens", limit: 100000000, plan: "api_token", expires_at: "2027-01-09T00:00:00Z" } } }, NOW);
  assert.doesNotMatch(withBalance, /updated /);
  assert.match(withBalance, /58\.7M tokens left of 100M/);
  assert.match(withBalance, /squad \$1\.50 in 5h/);
});

test("the All models row is there only with models, and carries its id", () => {
  // Catches: an All models row drawn over an empty model list.
  assert.equal(allModelsRow("a-all", []), "");
  assert.match(allModelsRow("a-all", [{ n: "m", on: true }]), /<input type="checkbox" id="a-all">/);
});
