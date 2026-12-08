import test from "node:test";
import assert from "node:assert/strict";
import { quotaCard } from "../../scripts/omi_board/web/quota.js";

const NOW = Date.parse("2026-12-08T10:00:00Z");
test("quotaCard subscription", () => {
  const a = { name: "sub-main", kind: "subscription", has_secret: true, enabled: true,
    usage: { observed_at: "2026-12-08T09:58:00Z", five_hour: { utilization: 0.62, resets_at: "2026-12-08T11:40:00Z", status: "allowed" },
      seven_day: { utilization: 0.85, resets_at: "2026-12-11T12:00:00Z", status: "allowed" }, squad: { five_hour: { cost: 4.12, tokens: 1 } } } };
  const c = quotaCard(a, NOW);
  assert.deepEqual(c.bars.map((b) => [b.label, b.pct, b.tone]), [["5h", 62, "ok"], ["7d", 85, "warn"]]);
  assert.match(c.note, /squad \$4\.12/);
});
test("quotaCard api and unknown", () => {
  assert.deepEqual(quotaCard({ name: "ds", kind: "api", has_secret: true, enabled: true }, NOW).bars, null);
  assert.equal(quotaCard({ name: "ds", kind: "api", has_secret: true, enabled: true }, NOW).note, "per token");
  assert.equal(quotaCard({ name: "s", kind: "subscription", has_secret: true, enabled: true, usage: {} }, NOW).note, "unknown");
});
