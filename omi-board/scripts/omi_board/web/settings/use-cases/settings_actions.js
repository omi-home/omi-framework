// Settings actions: validate with the model, call the api, return the new show (or throw today's message).
import { GO, PRESETS, validateAccount, wizPresets, wizStep3Models, wizStep3Requests, wizardBody } from "../model/settings_model.js";
import { fetchModels, call, load } from "../api/settings_api.js";

export async function loadShow() { return load(); }
export async function fetchAccountModels(name) { return fetchModels(name); }
export async function setAccountEnabled(name, enabled) { return call("PUT", `/api/settings/account/${enc(name)}`, { enabled }); }
export async function setProfileEnabled(name, enabled) { return call("PUT", `/api/settings/profile/${enc(name)}`, { enabled }); }
export async function moveAccount(name, priority) { return call("PUT", `/api/settings/account/${enc(name)}/priority`, { priority }); }
export async function moveProfile(name, position) { return call("PUT", `/api/settings/profile/${enc(name)}/position`, { position }); }

const enc = encodeURIComponent;
const accOf = (data, n) => data?.accounts?.find((a) => a.name === n);

// form: {kind, name, protocol, auth_header, base_url, secret, prices, models:{keep,fast}, editingName}
// data: the current show payload (for the models diff after the edit).
export async function saveAccount(form, data) {
  const err = validateAccount(form);
  if (err) throw new Error(err);
  const body = { base_url: form.base_url ?? null, protocol: form.protocol ?? null, auth_header: form.auth_header ?? null };
  if (form.kind === "subscription") for (const k of ["base_url", "protocol", "auth_header"]) delete body[k];
  else body.prices = form.prices || {};
  if (form.secret) body.secret = form.secret;
  for (const k of ["quota_source", "min_balance", "quota_url"]) if (k in form) body[k] = form[k] ?? null;
  if (form.editingName && form.name !== form.editingName) body.rename = form.name;
  let show = await call("PUT", `/api/settings/account/${enc(form.editingName || form.name)}`, body);
  const keep = form.models?.keep || [];
  const have = accOf(show, form.name)?.models || accOf(data, form.name)?.models || [];
  const add = keep.filter((m) => !have.includes(m)), remove = have.filter((m) => !keep.includes(m));
  const fast = form.models?.fast ?? null;
  if (add.length || remove.length || fast !== (accOf(show, form.name)?.fast_model ?? null)) {
    try {
      show = await call("PUT", `/api/settings/account/${enc(form.name)}/models`, { add, remove, fast });
    } catch (e) {
      e.show = show;
      throw e;
    }
  }
  return show;
}

// form: {name, role, harness, model, effort, level, account}; data.editingName set when editing.
export async function saveProfile(form, data) {
  if (!form.name || !form.model) throw new Error("Name and model are required.");
  const v = { name: form.name, role: form.role, harness: form.harness, model: form.model, effort: form.effort, level: form.level, account: form.account || null };
  if (data?.editingName) {
    const { name, ...rest } = v;
    return call("PUT", `/api/settings/profile/${enc(data.editingName)}`, name !== data.editingName ? { ...rest, rename: name } : rest);
  }
  return call("POST", "/api/settings/profile", v);
}

export async function saveSetting(key, value) {
  return call("PUT", `/api/settings/setting/${enc(key)}`, { value });
}

export async function deleteThing(kind, name) {
  return call("DELETE", `/api/settings/${kind}/${enc(name)}`);
}

// Wizard step machine over `state` (mutated like today's wiz). Steps 1 is paint-only
// in the page; steps 2-3 write here and return the latest show.
export async function wizardNext(state, data, secret) {
  if (state.step === 1) {
    if (state.provider.startsWith("api:")) {
      const first = wizPresets(state.provider)[0];
      const v = PRESETS[first];
      if (v) { state.preset = first; state.url = v.url; state.auth = v.auth; }
    }
    state.step = 2;
    return data;
  }
  if (state.step === 2) {
    const go = state.provider === GO.id, isApi = go || state.provider.startsWith("api:");
    const f = { kind: isApi ? "api" : "subscription", name: state.name, protocol: go ? "openai-chat" : isApi ? state.provider.slice(4) : null, auth_header: state.auth, base_url: go ? GO.url : state.url };
    const bad = validateAccount(f);
    if (bad) throw new Error(bad);
    const body = wizardBody(state, data.quota_sources);
    if (secret) body.secret = secret;
    let show = await call("POST", "/api/settings/account", body);
    state.created = state.name;
    const have = accOf(show, state.name)?.models || [];
    const names = []; state.fetchErr = "";
    if (secret) { try { names.push(...(await fetchModels(state.name))); } catch (e) { state.fetchErr = e.message; } }
    state.models = wizStep3Models(have, show.profiles || data?.profiles || [], isApi, names).map((n) => ({ n, on: true }));
    state.step = 3;
    return show;
  }
  const keep = state.models.filter((m) => m.on).map((m) => m.n);
  const cur = accOf(data, state.created);
  let show = data;
  for (const [method, path, body] of wizStep3Requests(state.created, keep, cur?.models || [], cur?.enabled)) {
    try {
      show = await call(method, path, body);
    } catch (e) {
      if (show !== data) e.show = show;
      throw e;
    }
  }
  return show;
}
