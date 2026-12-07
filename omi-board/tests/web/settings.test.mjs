import test from "node:test";
import assert from "node:assert/strict";
import { accountStatus, usageBar, pinOptions, pinState, modelOptions, validateAccount, PRESETS } from "../../scripts/omi_board/web/settings.js";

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
  const values = pinOptions(accounts, "claudecode", { claudecode: ["subscription", "anthropic-messages"] }).map((o) => o.value);
  assert.deepEqual(values, ["", "sub", "ds"]);
  assert.deepEqual(pinOptions(accounts, "claudecode").map((o) => o.value), ["", "sub", "ds"]);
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
});

test("pinState", () => {
  const accts = [acct({ name: "on" }), acct({ name: "off", enabled: false })];
  assert.equal(pinState({ account: "on" }, accts), "ok");
  assert.equal(pinState({ account: "off" }, accts), "off");
  assert.equal(pinState({ account: null }, accts), "none");
});
