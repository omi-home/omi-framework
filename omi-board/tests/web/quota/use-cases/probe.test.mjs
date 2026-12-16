import test from "node:test";
import assert from "node:assert/strict";
import { probeAccount } from "../../../../scripts/omi_board/web/quota/use-cases/probe.js";

test("probeAccount posts today's probe with the CSRF header and returns ok", async () => {
  const calls = [];
  globalThis.fetch = async (path, opts) => { calls.push({ path, opts }); return { ok: true, status: 200, json: async () => ({}) }; };
  const r = await probeAccount("sub one", "tok-q");
  assert.deepEqual(r, { ok: true, error: null });
  assert.equal(calls[0].path, "/api/settings/account/sub%20one/probe");
  assert.equal(calls[0].opts.method, "POST");
  assert.equal(calls[0].opts.headers["X-CSRF-Token"], "tok-q");
  assert.equal(calls[0].opts.body, "{}");
});

test("probeAccount surfaces today's error message on failure", async () => {
  globalThis.fetch = async () => ({ ok: false, status: 400, json: async () => ({ error: "no token" }) });
  assert.deepEqual(await probeAccount("s", "t"), { ok: false, error: "no token" });
  globalThis.fetch = async () => ({ ok: false, status: 500, json: async () => ({}) });
  assert.deepEqual(await probeAccount("s", "t"), { ok: false, error: "Probe failed (500)" });
  globalThis.fetch = async () => { throw new Error("down"); };
  assert.deepEqual(await probeAccount("s", "t"), { ok: false, error: "Probe failed" });
});
