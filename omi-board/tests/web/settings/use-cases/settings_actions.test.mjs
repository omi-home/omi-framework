import test from "node:test";
import assert from "node:assert/strict";
import { saveAccount, saveProfile, saveSetting, deleteThing, wizardNext } from "../../../../scripts/omi_board/web/settings/use-cases/settings_actions.js";
import { load } from "../../../../scripts/omi_board/web/settings/api/settings_api.js";

const SHOW = { accounts: [{ name: "ds", kind: "api", models: ["a"], fast_model: null, enabled: true }],
  profiles: [], settings: { max_parallel: 2 }, history: [], harnesses: {}, subscriptions: [] };

function stubFetch(handler) {
  const calls = [];
  globalThis.fetch = async (path, opts) => {
    calls.push({ path, opts });
    return handler(path, opts, calls);
  };
  return calls;
}
async function primeCsrf(token) {
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ...SHOW, csrf: token }) });
  await load();
}
const okJson = (body = SHOW) => ({ ok: true, status: 200, json: async () => body });

test("saveAccount sends today's method, path, X-CSRF header and body", async () => {
  await primeCsrf("tok-1");
  const calls = stubFetch(() => okJson());
  const form = { kind: "api", name: "ds", protocol: "openai-chat", auth_header: null, base_url: "https://api.example/v1", secret: "sk-test", prices: {}, models: { keep: ["a"], fast: null }, editingName: "ds" };
  const data = { accounts: [{ name: "ds", kind: "api", models: [], fast_model: null }] };
  const out = await saveAccount(form, data);
  assert.deepEqual(out, SHOW);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/api/settings/account/ds");
  assert.equal(calls[0].opts.method, "PUT");
  assert.equal(calls[0].opts.headers["X-CSRF-Token"], "tok-1");
  assert.deepEqual(JSON.parse(calls[0].opts.body), { base_url: "https://api.example/v1", protocol: "openai-chat", auth_header: null, prices: {}, secret: "sk-test" });
});

test("saveAccount validates with the model before any fetch", async () => {
  await primeCsrf("tok-1");
  const calls = stubFetch(() => okJson());
  const form = { kind: "api", name: "  ", protocol: "openai-chat", auth_header: null, base_url: "https://x", secret: "" };
  await assert.rejects(saveAccount(form, { accounts: [] }), /Name is required/);
  assert.equal(calls.length, 0);
});

test("saveAccount attaches the renamed show to a failed models PUT", async () => {
  await primeCsrf("tok-eshow");
  const renamed = { ...SHOW, accounts: [{ name: "ds2", kind: "api", models: ["a"], fast_model: null, enabled: true }] };
  let n = 0;
  stubFetch(() => {
    n += 1;
    if (n === 1) return okJson(renamed);
    return { ok: false, status: 400, json: async () => ({ error: "models refused" }) };
  });
  const form = { kind: "api", name: "ds2", protocol: "openai-chat", auth_header: null, base_url: "https://api.example/v1", secret: "", prices: {}, models: { keep: ["a", "b"], fast: null }, editingName: "ds" };
  const data = { accounts: [{ name: "ds", kind: "api", models: ["a"], fast_model: null }] };
  await assert.rejects(saveAccount(form, data), (e) => {
    assert.equal(e.message, "models refused");
    assert.deepEqual(e.show, renamed);
    assert.equal(e.show.accounts[0].name, "ds2");
    return true;
  });
});

test("saveProfile sends today's method, path and body", async () => {
  await primeCsrf("tok-2");
  const calls = stubFetch(() => okJson());
  const form = { name: "p-new", role: "engineer", harness: "claudecode", model: "sonnet", effort: "medium", level: "low", account: null };
  await saveProfile(form, { accounts: [], profiles: [] });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/api/settings/profile");
  assert.equal(calls[0].opts.method, "POST");
  assert.equal(calls[0].opts.headers["X-CSRF-Token"], "tok-2");
  assert.deepEqual(JSON.parse(calls[0].opts.body), { ...form, off_hours: null });
});

test("saveProfile on an edit keeps off hours when only the model changes", async () => {
  await primeCsrf("tok-p-edit");
  const calls = stubFetch(() => okJson());
  const off = "mon-fri 08:00-11:00,13:00-17:00";
  const form = { name: "p", role: "engineer", harness: "claudecode", model: "opus", effort: "medium", level: "low", account: null, off_hours: off };
  await saveProfile(form, { editingName: "p", accounts: [], profiles: [] });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/api/settings/profile/p");
  assert.equal(calls[0].opts.method, "PUT");
  const { name, ...rest } = form;
  assert.deepEqual(JSON.parse(calls[0].opts.body), rest);
});

test("saveProfile sends off_hours null when the field is empty", async () => {
  await primeCsrf("tok-p-clear");
  const calls = stubFetch(() => okJson());
  const form = { name: "p", role: "engineer", harness: "claudecode", model: "sonnet", effort: "medium", level: "low", account: null, off_hours: "" };
  await saveProfile(form, { editingName: "p", accounts: [], profiles: [] });
  assert.equal(JSON.parse(calls[0].opts.body).off_hours, null);
});

test("saveSetting sends today's method, path and body", async () => {
  await primeCsrf("tok-3");
  const calls = stubFetch(() => okJson());
  await saveSetting("max_parallel", 4);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/api/settings/setting/max_parallel");
  assert.equal(calls[0].opts.method, "PUT");
  assert.deepEqual(JSON.parse(calls[0].opts.body), { value: 4 });
});

test("deleteThing sends today's DELETE path", async () => {
  await primeCsrf("tok-4");
  const calls = stubFetch(() => okJson());
  await deleteThing("account", "ds test");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/api/settings/account/ds%20test");
  assert.equal(calls[0].opts.method, "DELETE");
});

test("wizardNext step 3 attaches the first show when the second write fails", async () => {
  await primeCsrf("tok-wiz3");
  const afterModels = { ...SHOW, accounts: [{ name: "w1", kind: "api", models: ["m1"], fast_model: null, enabled: false }] };
  let n = 0;
  stubFetch(() => {
    n += 1;
    if (n === 1) return okJson(afterModels);
    return { ok: false, status: 400, json: async () => ({ error: "enable refused" }) };
  });
  const state = { step: 3, provider: "api:openai-chat", name: "w1", preset: "Custom", url: "", auth: "bearer",
    models: [{ n: "m1", on: true }], fetchErr: "", created: "w1" };
  const data = { accounts: [{ name: "w1", kind: "api", models: [], fast_model: null, enabled: false }], profiles: [], subscriptions: [] };
  await assert.rejects(wizardNext(state, data, "sk-w"), (e) => {
    assert.equal(e.message, "enable refused");
    assert.deepEqual(e.show, afterModels);
    return true;
  });
});

test("wizardNext step 3 has no show when the first write fails", async () => {
  await primeCsrf("tok-wiz3b");
  stubFetch(() => ({ ok: false, status: 400, json: async () => ({ error: "models refused" }) }));
  const state = { step: 3, provider: "api:openai-chat", name: "w1", preset: "Custom", url: "", auth: "bearer",
    models: [{ n: "m1", on: true }], fetchErr: "", created: "w1" };
  const data = { accounts: [{ name: "w1", kind: "api", models: [], fast_model: null, enabled: true }], profiles: [], subscriptions: [] };
  await assert.rejects(wizardNext(state, data, "sk-w"), (e) => {
    assert.equal(e.message, "models refused");
    assert.equal(e.show, undefined);
    return true;
  });
});

test("wizardNext step 2 creates the account then fetches its models", async () => {
  await primeCsrf("tok-5");
  const created = { ...SHOW, accounts: [{ name: "w1", kind: "api", models: [], enabled: true }] };
  const calls = stubFetch((path) => path.endsWith("/fetch-models") ? okJson({ models: ["m1"] }) : okJson(created));
  const state = { step: 2, provider: "api:openai-chat", name: "w1", preset: "Custom", url: "https://api.example/v1", auth: "bearer",
    models: [], fetchErr: "", created: null };
  const data = { accounts: [], profiles: [], subscriptions: [] };
  const show = await wizardNext(state, data, "sk-w");
  assert.deepEqual(show, created);
  assert.equal(state.step, 3);
  assert.equal(state.created, "w1");
  assert.deepEqual(state.models, [{ n: "m1", on: true }]);
  assert.equal(calls[0].path, "/api/settings/account");
  assert.equal(calls[0].opts.method, "POST");
  assert.equal(calls[1].path, "/api/settings/account/w1/fetch-models");
});

test("wizardNext step 2 posts the quota source the host suggests", async () => {
  await primeCsrf("tok-wiz2");
  const calls = stubFetch(() => okJson({ ...SHOW, accounts: [{ name: "huy", kind: "api", models: [], enabled: false }] }));
  const state = { step: 2, provider: "api:openai-chat", name: "huy", preset: "Custom", url: "https://gateway.huyide.pro/v1", auth: "bearer", models: [], created: null };
  const data = { accounts: [], profiles: [], subscriptions: [],
    quota_sources: [{ id: "huyide-key-usage", kind: "api", suggest_hosts: ["gateway.huyide.pro"] }] };
  await wizardNext(state, data, "");
  const body = JSON.parse(calls[0].opts.body);
  assert.equal(body.quota_source, "huyide-key-usage");
  assert.equal(body.base_url, "https://gateway.huyide.pro/v1");
});

test("wizardNext step 2 of OpenCode Go posts the fixed account and fetches the models", async () => {
  await primeCsrf("tok-go");
  const calls = stubFetch((path) => path.endsWith("/fetch-models") ? okJson({ models: ["glm-5"] }) : okJson({ ...SHOW, accounts: [{ name: "go1", kind: "api", models: [], enabled: false }] }));
  const state = { step: 2, provider: "opencode-go", name: "go1", preset: "", url: "", auth: "bearer", models: [], created: null };
  await wizardNext(state, { accounts: [], profiles: [], subscriptions: [], quota_sources: [] }, "sk-go");
  const body = JSON.parse(calls[0].opts.body);
  assert.deepEqual([body.protocol, body.base_url, body.auth_header, body.quota_source], ["openai-chat", "https://opencode.ai/inference/go/openai/v1", null, "opencode-go"]);
  assert.equal(calls[1].path, "/api/settings/account/go1/fetch-models");
  assert.deepEqual(state.models, [{ n: "glm-5", on: true }]);
});

test("wizardNext step 2 of OpenCode Go with an empty name posts nothing", async () => {
  await primeCsrf("tok-go2");
  const calls = stubFetch(() => okJson(SHOW));
  const state = { step: 2, provider: "opencode-go", name: "", models: [], created: null };
  await assert.rejects(wizardNext(state, { accounts: [], profiles: [], subscriptions: [] }, "sk-go"), { message: "Name is required." });
  assert.equal(calls.length, 0);
});
