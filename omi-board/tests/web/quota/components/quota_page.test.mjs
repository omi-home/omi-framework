import test from "node:test";
import assert from "node:assert/strict";
import { quotaCard, showQuota } from "../../../../scripts/omi_board/web/quota/components/quota_page.js";

const NOW = Date.parse("2026-12-08T10:00:00Z");
test("quotaCard subscription", () => {
  const a = { name: "sub-main", kind: "subscription", has_secret: true, enabled: true,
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
  assert.equal(quotaCard({ name: "s", kind: "subscription", has_secret: true, enabled: true, usage: {} }, NOW).note, "unknown");
});

test("quotaCard source and error", () => {
  const w = { utilization: 0.1, resets_at: "2026-12-08T11:40:00Z", status: "allowed", source: "run" };
  const c = quotaCard({ name: "s", kind: "subscription", has_secret: true, enabled: true, last_error: "HTTP 401",
    usage: { observed_at: "2026-12-08T09:57:00Z", source: "run", five_hour: w, seven_day: null, squad: {} } }, NOW);
  assert.match(c.note, /^updated 3 min ago · from run/);
  assert.equal(c.error, "HTTP 401");
});

test("quotaCard names the newest sample's source, not a live window's", () => {
  // Catches: the source of the live 5h sample (run) shown although a newer read was stored.
  const w = { utilization: 0.1, resets_at: "2026-12-08T11:40:00Z", status: "allowed", source: "run" };
  const c = quotaCard({ name: "s", kind: "subscription", has_secret: true, enabled: true,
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
