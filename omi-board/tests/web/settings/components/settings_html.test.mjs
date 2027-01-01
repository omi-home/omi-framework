import test from "node:test";
import assert from "node:assert/strict";
import { usageBar } from "../../../../scripts/omi_board/web/settings/model/settings_model.js";
import { allModelsRow, quotaCell, historyList, KEYS, PICK_MODES, REFRESH_PRESETS, stepper, refreshSeg, thresholdSlider, squadHelp, levelBadge, TABS, TAB_PANEL_ID, DIALOGS, accountsPanel, harnessesPanel, providersPanel, squadPanel } from "../../../../scripts/omi_board/web/settings/components/settings_html.js";
import * as H from "../../../../scripts/omi_board/web/settings/components/settings_html.js";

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

test("squadHelp says what the threshold does", () => {
  // Catches: help text that does not say what happens at the threshold for each quota_stop value.
  assert.equal(squadHelp("quota_threshold", { quota_threshold: 100, quota_stop: "on" }),
    "Off: subscriptions are used up to their limit.");
  assert.equal(squadHelp("quota_threshold", { quota_threshold: 70, quota_stop: "off" }),
    "Use a subscription last once its 5h or weekly use passes 70%. 100 = off.");
  assert.equal(squadHelp("quota_threshold", { quota_threshold: 70 }),
    "Use a subscription last once its 5h or weekly use passes 70%. 100 = off.");
  assert.equal(squadHelp("quota_threshold", { quota_threshold: 70, quota_stop: "on" }),
    "Give a subscription no new run once its 5h or weekly use passes 70%. 100 = off.");
  assert.equal(squadHelp("quota_stop", { quota_threshold: 70, quota_stop: "off" }),
    "At the threshold a subscription still runs when no other account can.");
  assert.equal(squadHelp("quota_stop", { quota_threshold: 70 }),
    "At the threshold a subscription still runs when no other account can.");
  assert.equal(squadHelp("quota_stop", { quota_threshold: 70, quota_stop: "on" }),
    "At the threshold a subscription rests until its window resets. Running agents go on.");
});

test("squadPanel shows the stop switch", () => {
  // Catches: no stop row below the threshold, or aria-pressed not following the stored quota_stop.
  const html = squadPanel({ quota_threshold: 70, quota_stop: "on" }, ctx);
  const quota = html.slice(html.indexOf('aria-label="Quota and accounts"'));
  const row = quota.split('<div class="row">').find((r) => r.includes("<b>Stop at the threshold</b>"));
  assert.ok(row, "row in the Quota and accounts section");
  assert.ok(quota.indexOf("<b>Quota threshold</b>") < quota.indexOf("<b>Stop at the threshold</b>"));
  assert.match(row, /aria-label="Stop at the threshold"/);
  assert.match(row, /data-stop="off" aria-pressed="false">Off<\/button>/);
  assert.match(row, /data-stop="on" aria-pressed="true">On<\/button>/);
  assert.match(row, /id="h-quota_stop"/);
  const off = squadPanel({ quota_threshold: 70, quota_stop: "off" }, ctx);
  assert.match(off, /data-stop="off" aria-pressed="true">Off<\/button>/);
  assert.match(off, /data-stop="on" aria-pressed="false">On<\/button>/);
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

test("the accounts panel leaves the threshold rule to the Squad tab", () => {
  // Catches: the Accounts tab claiming unpinned runs skip subscriptions above the threshold.
  const html = accountsPanel(NOW2, ctx);
  assert.doesNotMatch(html, /above the quota threshold/);
  assert.match(html, /When every subscription is resting the squad stops with/);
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

const hmOf = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
const baseProf = (o = {}) => ({ name: "p1", role: "engineer", level: "medium", position: 1, harness: "claudecode",
  model: "sonnet", effort: "medium", account: null, enabled: true, ...o });
function boardOf(p, now = Date.now()) {
  const data = { ...renderData, profiles: [p] };
  return H.profilesBoard(data, { data, flashName: null }, now);
}
function cardOf(p, now = Date.now()) {
  const html = boardOf(p, now);
  return html.slice(html.indexOf("<article"), html.indexOf("</article>") + 10);
}
const chipsOf = (card) => {
  const start = card.indexOf('<div class="chips">'), end = card.indexOf("</div>", start);
  return [...card.slice(start, end).matchAll(/<span class="chip[^"]*"[^>]*>([^<]*)<\/span>/g)].map((m) => m[1]);
};

test("a profile in its off hours gets a trailing warn chip and its hours in the foot", () => {
  const now = Date.now(), until = new Date(now + 3600e3);
  const p = baseProf({ off_hours: "mon-fri 08:00-11:00,13:00-17:00", off_until: until.toISOString() });
  const html = boardOf(p, now), card = cardOf(p, now);
  assert.match(html, /aria-label="medium profiles"/);
  assert.match(card, /<span class="pos">1<\/span>/);
  assert.match(card, /data-pmv="p1" data-d="-1"/);
  assert.match(card, /data-pmv="p1" data-d="1"/);
  assert.equal(chipsOf(card).at(-1), `off until ${hmOf(until)}`);
  assert.match(card, new RegExp(`<span class="chip dot" style="--c:var\\(--st-progress\\)">off until ${hmOf(until)}</span></div>`));
  assert.ok(card.includes('<div class="foot"><span>Off hours Mon-Fri 08:00-11:00, 13:00-17:00</span><span class="sp">Use '));
});

test("no off-until chip when the stamp is past, null or missing", () => {
  const now = Date.now();
  for (const off_until of [new Date(now - 3600e3).toISOString(), null, undefined]) {
    const p = baseProf({ off_hours: "mon-fri 08:00-11:00,13:00-17:00", ...(off_until === undefined ? {} : { off_until }) });
    const card = cardOf(p, now);
    assert.ok(!chipsOf(card).some((c) => c.startsWith("off until")), String(off_until));
    assert.ok(!card.includes("off until"));
  }
});

test("a profile turned off shows the off chip, no off-until chip, and still shows its hours", () => {
  const now = Date.now(), until = new Date(now + 3600e3);
  const card = cardOf(baseProf({ enabled: false, off_hours: "mon-fri 08:00-11:00,13:00-17:00", off_until: until.toISOString() }), now);
  assert.equal(chipsOf(card).at(-1), "off");
  assert.ok(!card.includes("off until"));
  assert.ok(card.includes('<div class="foot"><span>Off hours Mon-Fri 08:00-11:00, 13:00-17:00</span><span class="sp">Use '));
});

test("a profile without off hours renders its card exactly as before", () => {
  assert.equal(cardOf(baseProf()), `<article class="card  "><div class="top"><span class="pos">1</span><div class="title"><b>p1</b></div>
    <div class="acts"><button class="icon-btn" aria-label="Move p1 up" data-pmv="p1" data-d="-1" disabled><svg class="i" viewBox="0 0 24 24" ><path d="m6 15 6-6 6 6"/></svg></button><button class="icon-btn" aria-label="Move p1 down" data-pmv="p1" data-d="1" disabled><svg class="i" viewBox="0 0 24 24" ><path d="m6 9 6 6 6-6"/></svg></button><button class="icon-btn" aria-label="Edit p1" data-ep="p1"><svg class="i" viewBox="0 0 24 24" ><path d="M4 20h4L19 9l-4-4L4 16z"/></svg></button><button class="icon-btn del" aria-label="Delete p1" data-del="profile" data-name="p1"><svg class="i" viewBox="0 0 24 24" ><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg></button></div></div><div class="chips"><span class="chip" style="--c:var(--accent)">engineer</span><span class="chip" style="--c:var(--st-done)">Claude Code</span><span class="chip" style="--c:var(--text-muted)">sonnet</span><span class="chip" style="--c:var(--text-muted)">effort medium</span><span class="chip" style="--c:var(--st-progress)">any subscription</span><span class="chip" style="--c:var(--text-muted)">subscription</span></div>
    <div class="foot"><span class="sp">Use <label class="sw" title="On: the squad may pick it"><input type="checkbox" role="switch" aria-label="Use p1" data-pen="p1" checked><span class="k"></span></label></span></div></article>`);
});

test("profile dialog has the Off hours field after Level and Effort", () => {
  const field = '<div class="field full"><label for="p-offh">Off hours</label><input id="p-offh" autocomplete="off" placeholder="mon-fri 08:00-11:00,13:00-17:00"><span class="hint">local time; new work goes to the next profile of the level; empty: never off</span></div>';
  assert.ok(H.DIALOGS.includes(field));
  const start = H.DIALOGS.indexOf('<dialog id="dlg-prof"');
  const prof = H.DIALOGS.slice(start, H.DIALOGS.indexOf("</dialog>", start));
  assert.ok(prof.indexOf('for="p-eff"') < prof.indexOf('for="p-offh"'));
  assert.ok(prof.indexOf('for="p-offh"') < prof.indexOf('for="p-acc"'));
});
