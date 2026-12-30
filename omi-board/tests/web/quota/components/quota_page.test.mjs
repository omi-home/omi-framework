import test from "node:test";
import assert from "node:assert/strict";
import { quotaCard, showQuota } from "../../../../scripts/omi_board/web/quota/components/quota_page.js";

const NOW = Date.parse("2026-12-08T10:00:00Z");
test("quotaCard subscription", () => {
  const a = { name: "sub-main", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: "2026-12-08T09:58:00Z", five_hour: { utilization: 0.62, resets_at: "2026-12-08T11:40:00Z", status: "allowed" },
      seven_day: { utilization: 0.85, resets_at: "2026-12-11T12:00:00Z", status: "allowed" }, squad: { five_hour: { cost: 4.12, tokens: 1 } } } };
  const c = quotaCard(a, NOW);
  assert.deepEqual(c.bars.map((b) => [b.label, b.pct, b.tone]), [["5h", 62, "ok"], ["7d", 85, "warn"]]);
  assert.match(c.note, /squad \$4\.12/);
  assert.match(c.note, / · squad \$4\.12$/);
});

test("quotaCard api and unknown", () => {
  assert.deepEqual(quotaCard({ name: "ds", kind: "api", has_secret: true, enabled: true }, NOW).bars, null);
  assert.equal(quotaCard({ name: "ds", kind: "api", has_secret: true, enabled: true }, NOW).note, "per token");
  assert.equal(quotaCard({ name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true, usage: {} }, NOW).note, "unknown");
});

test("quotaCard source and error", () => {
  const w = { utilization: 0.1, resets_at: "2026-12-08T11:40:00Z", status: "allowed", source: "run" };
  const c = quotaCard({ name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true, last_error: "HTTP 401",
    usage: { observed_at: "2026-12-08T09:57:00Z", source: "run", five_hour: w, seven_day: null, squad: {} } }, NOW);
  assert.match(c.note, /^updated 3 min ago · from run/);
  assert.equal(c.error, "HTTP 401");
});

test("quotaCard names the newest sample's source, not a live window's", () => {
  // Catches: the source of the live 5h sample (run) shown although a newer read was stored.
  const w = { utilization: 0.1, resets_at: "2026-12-08T11:40:00Z", status: "allowed", source: "run" };
  const c = quotaCard({ name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: "2026-12-08T09:59:00Z", source: "read", five_hour: w, seven_day: null, squad: {} } }, NOW);
  assert.match(c.note, /from read/);
});

test("showQuota resolves to the loaded payload", async () => {
  const payload = { accounts: [], history: [] };
  globalThis.fetch = async () => ({ ok: true, json: async () => payload });
  const el = {};
  assert.deepEqual(await showQuota(el), payload);
  globalThis.fetch = async () => ({ ok: false, status: 500 });
  assert.equal(await showQuota(el), null);
});

test("quotaCard of a balance account and of one without a source", () => {
  const a = { name: "huy", kind: "api", has_secret: true, enabled: true, quota_source: "huyide-key-usage", usage: { observed_at: "2026-12-08T09:58:00Z", source: "read",
    balance: { amount: 58675905, unit: "tokens", limit: 100000000, plan: "api_token", expires_at: "2027-01-09T00:00:00Z" } } };
  const c = quotaCard(a, NOW);
  assert.match(c.note, /^58\.7M tokens left of 100M/);
  assert.equal(c.bars[0].label, "used");
  assert.equal(quotaCard({ name: "ds", kind: "api", has_secret: true, enabled: true, quota_source: null }, NOW).note, "per token");
});

test("showQuota calls onData after a finished probe, not after an overtaken render", async (t) => {
  const sub = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true, usage: {} };
  const payload = { accounts: [sub], history: [], csrf: "t" };
  const realFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = realFetch; });
  globalThis.fetch = async () => ({ ok: true, json: async () => payload });
  const seen = [], el = {};
  await showQuota(el, (d) => seen.push(d));
  assert.equal(seen.length, 1);
  await el.onclick({ target: { closest: () => ({ dataset: { probe: "s" } }) } });
  assert.equal(seen.length, 2);
  assert.equal(seen[1], payload);
  const late = [], first = showQuota(el, (d) => late.push(d)), second = showQuota(el, () => {});
  await Promise.all([first, second]);
  assert.equal(late.length, 0);
});

test("the rail bar shows its reset on the row after the percent; a balance shows none", async (t) => {
  // Catches: the rail's bars without the reset text, or a balance bar with one.
  const realFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = realFetch; });
  const reset = new Date(Date.now() + 3 * 3600e3).toISOString();
  const sub = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: new Date().toISOString(), five_hour: { utilization: 0.62, resets_at: reset, status: "allowed" } } };
  const huy = { name: "huy", kind: "api", has_secret: true, enabled: true, quota_source: "huyide-key-usage",
    usage: { observed_at: new Date().toISOString(), source: "read", balance: { amount: 5, unit: "tokens", limit: 10, expires_at: "2999-01-01T00:00:00Z" } } };
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ accounts: [sub, huy], history: [], csrf: "t" }) });
  const el = {};
  await showQuota(el);
  const label = quotaCard(sub, Date.now()).bars[0].resetLabel;
  assert.match(el.innerHTML, new RegExp(`<b>62%</b><span class="rst">resets ${label}</span>`));
  assert.equal((el.innerHTML.match(/class="rst"/g) || []).length, 1);
});
