import test from "node:test";
import assert from "node:assert/strict";
import { quotaCard, showQuota } from "../../../../scripts/omi_board/web/quota/components/quota_page.js";

const NOW = Date.parse("2026-12-08T10:00:00Z");
const iso = (offsetMs) => new Date(Date.now() + offsetMs).toISOString();

async function render(accounts) {
  const real = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ accounts, history: [], csrf: "t" }) });
  try {
    const el = {};
    await showQuota(el);
    return el.innerHTML;
  } finally {
    globalThis.fetch = real;
  }
}

const window5h = (offsetMs = 3 * 3600e3, pct = 0.62) => ({ utilization: pct, resets_at: iso(offsetMs), status: "allowed" });

test("quotaCard subscription", () => {
  const a = { name: "sub-main", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: "2026-12-08T09:58:00Z", five_hour: { utilization: 0.62, resets_at: "2026-12-08T11:40:00Z", status: "allowed" },
      seven_day: { utilization: 0.85, resets_at: "2026-12-11T12:00:00Z", status: "allowed" }, squad: { five_hour: { cost: 4.12, tokens: 1 } } } };
  const c = quotaCard(a, NOW);
  assert.deepEqual(c.bars.map((b) => [b.label, b.pct, b.tone]), [["5h", 62, "ok"], ["Week", 85, "warn"]]);
  assert.match(c.tip, /squad \$4\.12 in 5h$/);
  assert.match(c.tip, /updated 2 min ago · from run/);
});

test("quotaCard api and unknown", () => {
  const c = quotaCard({ name: "ds", kind: "api", has_secret: true, enabled: true }, NOW);
  assert.equal(c.bars, null);
  assert.equal(c.text, "per token");
  assert.equal(quotaCard({ name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true, usage: {} }, NOW).tip, "unknown");
});

test("quotaCard source and error", () => {
  const w = { utilization: 0.1, resets_at: "2026-12-08T11:40:00Z", status: "allowed", source: "run" };
  const c = quotaCard({ name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true, last_error: "HTTP 401",
    usage: { observed_at: "2026-12-08T09:57:00Z", source: "run", five_hour: w, seven_day: null, squad: {} } }, NOW);
  assert.match(c.tip, /^updated 3 min ago · from run/);
  assert.equal(c.error, "HTTP 401");
});

test("quotaCard names the newest sample's source, not a live window's", () => {
  // Catches: the source of the live 5h sample (run) shown although a newer read was stored.
  const w = { utilization: 0.1, resets_at: "2026-12-08T11:40:00Z", status: "allowed", source: "run" };
  const c = quotaCard({ name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: "2026-12-08T09:59:00Z", source: "read", five_hour: w, seven_day: null, squad: {} } }, NOW);
  assert.match(c.tip, /from read/);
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
  assert.match(c.tip, /^58\.7M tokens left of 100M/);
  assert.equal(c.bars[0].label, "Used");
  assert.equal(c.bars[0].resetLabel, "");
  assert.equal(c.bars[0].left, undefined);
  assert.equal(quotaCard({ name: "ds", kind: "api", has_secret: true, enabled: true, quota_source: null }, NOW).text, "per token");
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

test("the rail row shows the time left and its tooltip the exact reset", async () => {
  // Catches: the rail leaving out the time left, or printing the reset text again on the row.
  const reset = iso(3 * 3600e3);
  const sub = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: iso(-2 * 60e3), five_hour: { utilization: 0.62, resets_at: reset, status: "allowed" } } };
  const html = await render([sub]);
  const label = quotaCard(sub, Date.now()).bars[0].resetLabel;
  assert.match(html, new RegExp(`title="62% used, resets ${label}"`));
  assert.match(html, /<span class="qr">[^<]+<\/span>/);
  assert.match(html, /role="img" aria-label="5h: 62% used"/);
  assert.doesNotMatch(html, /class="rst"/);
});

test("a ready account shows a dot, name, age and rows with no state word", async () => {
  const sub = { name: "gg.tintran", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: iso(-2 * 60e3), five_hour: window5h(), seven_day: { utilization: 0.34, resets_at: iso(3 * 86400e3), status: "allowed" } } };
  const html = await render([sub]);
  assert.match(html, /<li class="qacc">/);
  assert.match(html, /<i class="dot ok" title="ready"><\/i>/);
  assert.match(html, /<b title="[^"]*">gg\.tintran<\/b>/);
  assert.match(html, /<span class="qage">2m<\/span>/);
  assert.equal((html.match(/class="qrow"/g) || []).length, 2);
  assert.match(html, /data-probe="gg\.tintran"/);
  assert.doesNotMatch(html, /class="qstate/);
});

test("a resting account with a last error keeps the rest dot and shows the error", async () => {
  // Catches: a last error turning a resting account's dot into fail.
  const sub = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    resting_until: iso(90 * 60e3), last_error: "usage limit: five_hour rejected", usage: { observed_at: iso(-2 * 60e3), five_hour: window5h() } };
  const html = await render([sub]);
  assert.match(html, /<i class="dot rest" title="usage limit: five_hour rejected"><\/i>/);
  assert.match(html, /<div class="qstate fail">usage limit: five_hour rejected<\/div>/);
  assert.equal((html.match(/class="qrow"/g) || []).length, 1);
});

test("a ready account's dot is ok without an error and fail with last_error", async () => {
  const sub = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: iso(-2 * 60e3), five_hour: window5h() } };
  assert.match(await render([sub]), /<i class="dot ok" title="ready"><\/i>/);
  assert.match(await render([{ ...sub, last_error: "HTTP 401" }]), /<i class="dot fail" title="HTTP 401"><\/i>/);
});

test("a resting account says until when under its rows", async () => {
  const sub = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    resting_until: iso(90 * 60e3), usage: { observed_at: iso(-2 * 60e3), five_hour: window5h() } };
  const html = await render([sub]);
  assert.match(html, /<i class="dot rest" title="resting until/);
  assert.match(html, /<div class="qstate rest">resting until \d\d:\d\d<\/div>/);
  assert.equal((html.match(/class="qrow"/g) || []).length, 1);
});

test("a failed read shows the error and keeps the rows it still has", async () => {
  const sub = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true, last_error: "HTTP 401",
    usage: { observed_at: iso(-3 * 3600e3), five_hour: window5h() } };
  const html = await render([sub]);
  assert.match(html, /<i class="dot fail" title="HTTP 401"><\/i>/);
  assert.match(html, /<div class="qstate fail">HTTP 401<\/div>/);
  assert.equal((html.match(/class="qrow"/g) || []).length, 1);
});

test("a window that reset since the read has no row", async () => {
  const a = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: "2026-12-08T09:58:00Z", five_hour: { utilization: 0.9, resets_at: "2026-12-08T08:00:00Z", status: "allowed" } } };
  assert.deepEqual(quotaCard(a, NOW).bars, []);
  const html = await render([a]);
  assert.doesNotMatch(html, /class="qrow"/);
  assert.doesNotMatch(html, /-\d/);
});

test("a balance without windows shows Used without a time and keeps the balance on hover", () => {
  const a = { name: "huy", kind: "api", has_secret: true, enabled: true, quota_source: "huyide-key-usage", usage: { observed_at: "2026-12-08T09:58:00Z", source: "read",
    balance: { amount: 58675905, unit: "tokens", limit: 100000000, plan: "api_token", expires_at: "2027-01-09T00:00:00Z" } } };
  const c = quotaCard(a, NOW);
  assert.equal(c.bars[0].label, "Used");
  assert.equal(c.bars[0].resetLabel, "");
  assert.match(c.tip, /^58\.7M tokens left of 100M/);
});

test("off accounts come last as one line each with the balance and tooltip", async () => {
  const ready = { name: "gg.tintran", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: iso(-2 * 60e3), five_hour: window5h() } };
  const off = { name: "HuyIDE-v2", kind: "api", has_secret: true, enabled: false, quota_source: "huyide-key-usage",
    usage: { observed_at: iso(-3 * 86400e3), source: "read",
      balance: { amount: 849700000, unit: "tokens", limit: 1000000000, plan: "api_token", expires_at: iso(15 * 86400e3) } } };
  const html = await render([off, ready]);
  assert.ok(html.indexOf('class="qacc"') < html.indexOf('class="qoff"'));
  assert.match(html, /<li class="qoff"><div title="[^"]*"><i class="dot off"><\/i><b>HuyIDE-v2<\/b><span>849\.7M tokens left of 1000M<\/span><\/div><\/li>/);
  const title = html.match(/<li class="qoff"><div title="([^"]*)"/)[1];
  assert.match(title, /^15% used, /);
  assert.match(title, /updated 3 d ago/);
  assert.doesNotMatch(html, /data-probe="HuyIDE-v2"/);
});

test("an off account with no quota source and an API key says per token", async () => {
  const off = { name: "revid-api", kind: "api", has_secret: true, enabled: false, quota_source: null, prices: { input: 1, output: 2 } };
  const html = await render([off]);
  assert.match(html, /<i class="dot off"><\/i><b>revid-api<\/b><span>per token<\/span>/);
  assert.match(html, /title="no quota to read"/);
});

test("an off account's error is the last part of its tooltip", async () => {
  const off = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: false, last_error: "HTTP 401",
    usage: { observed_at: iso(-2 * 60e3), five_hour: window5h() } };
  const html = await render([off]);
  const title = html.match(/<li class="qoff"><div title="([^"]*)"/)[1];
  assert.ok(title.endsWith("HTTP 401"), title);
});

test("an off account's error is escaped in its tooltip", async () => {
  const off = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: false, last_error: "<b>bad</b>",
    usage: { observed_at: iso(-2 * 60e3), source: "read", five_hour: window5h() } };
  const html = await render([off]);
  const title = html.match(/<li class="qoff"><div title="([^"]*)"/)[1];
  assert.match(title, /&lt;b&gt;bad&lt;\/b&gt;/);
  assert.doesNotMatch(title, /<b>/);
});

test("an off account with no quota and an error has only the error in its tooltip", async () => {
  const off = { name: "revid-api", kind: "api", has_secret: true, enabled: false, quota_source: null, last_error: "HTTP 401" };
  const html = await render([off]);
  assert.match(html, /<li class="qoff"><div title="HTTP 401"><i class="dot off"><\/i>/);
});

test("the refresh button shows only with a quota source, and the age is short", async () => {
  const plain = { name: "plain", kind: "api", has_secret: true, enabled: true, quota_source: null };
  const html = await render([plain]);
  assert.match(html, /<li class="qacc">/);
  assert.doesNotMatch(html, /data-probe/);
  const sub = { name: "s", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: iso(-3 * 3600e3), five_hour: window5h() } };
  assert.equal(quotaCard(sub, Date.now()).age, "3h");
  const older = { ...sub, usage: { ...sub.usage, observed_at: iso(-2 * 86400e3) } };
  assert.equal(quotaCard(older, Date.now()).age, "2d");
});

test("an account name with markup is escaped in the card and its attributes", async () => {
  const sub = { name: "<b>x</b>", kind: "subscription", quota_source: "claude-subscription", has_secret: true, enabled: true,
    usage: { observed_at: iso(-2 * 60e3), five_hour: window5h() } };
  const html = await render([sub]);
  assert.doesNotMatch(html, /<b>x<\/b>/);
  assert.match(html, /<b title="[^"]*">&lt;b&gt;x&lt;\/b&gt;<\/b>/);
  assert.match(html, /aria-label="Refresh quota of &lt;b&gt;x&lt;\/b&gt;"/);
});
