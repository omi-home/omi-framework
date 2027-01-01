// Settings page: page state, draw, dialogs and event handlers. Pure markup lives in settings_html.js;
// writes go through use-cases/settings_actions.js (components never import the api layer).
import { esc } from "../../shared/model/html.js";
import { HARNESS_LABELS, PRESETS, deleteCheck, harnessOptions, modelOptions, moveNeighbour, pinOptions, quotaUrlPlaceholder, suggestSource, tabCounts, tickState, wizPresets, wizardFields, wizardProviders, wizardSource } from "../model/settings_model.js";
import { DIALOGS, KEYS, TABS, TAB_PANEL_ID, accountsPanel, allModelsRow, harnessesPanel, historyList, profilesBoard, providersPanel, squadHelp, squadPanel } from "./settings_html.js";
import { deleteThing, fetchAccountModels, loadShow, moveAccount, moveProfile, saveAccount as saveAccountAction, saveProfile as saveProfileAction, saveSetting as saveSettingAction, setAccountEnabled, setProfileEnabled, wizardNext } from "../use-cases/settings_actions.js";

let data = null, host = null, flashName = null, editing = null, editingProf = null, kind = "subscription";
let tab = "acc", pendingDel = null, wiz = null;
let mlist = [], mfast = null, qPicked = false;
const $ = (s) => document.querySelector(s);
const enc = encodeURIComponent;
const acc = (n) => data.accounts.find((a) => a.name === n);
function toast(msg, bad) {
  const t = $("#toast"); if (!t) return;
  t.textContent = msg; t.className = "toast on" + (bad ? " bad" : "");
  clearTimeout(t._h); t._h = setTimeout(() => (t.className = "toast"), 2600);
}
function ctx() { return { data, flashName }; }
function paintHistory() {
  const el = $("#rail-hist");
  if (el && data) el.innerHTML = historyList(data.history, Date.now());
}
async function applyShow(show) { if (!show?.accounts) return; data = { ...show, csrf: data?.csrf }; draw(); }
async function load(refresh = false) {
  const show = await loadShow();
  // A refresh (`showSettings(el, true)`, on every board beat) with an unchanged payload
  // leaves the DOM alone: repainting would drop scroll and focus. A first load and the
  // load after a failed save (`load()`) always draw, so a control keeps its saved value.
  const same = refresh && data && JSON.stringify({ ...show, csrf: data.csrf }) === JSON.stringify(data);
  if (same) { data = { ...data, csrf: show.csrf }; return; }   // keep the new load's CSRF token
  data = show; draw();
}

function draw() {
  if (!host || !data) return;
  const now = Date.now(), c = tabCounts(data);
  const panels = { prov: providersPanel(ctx()), acc: accountsPanel(now, ctx()), har: harnessesPanel(ctx()), squad: squadPanel(data.settings, ctx()),
    prof: `<section class="box"><header><div><h2>Profiles</h2><span class="sub">each task runs on the first profile of its level that can run</span></div></header>${profilesBoard(data, ctx(), now)}</section>` };
  host.innerHTML = `<div class="set-wrap"><div class="col">
    <div class="tabs" role="tablist" aria-label="Settings sections">${TABS.map(([id, l]) => `<button role="tab" id="t-${id}" aria-controls="${TAB_PANEL_ID(id)}" aria-selected="${id === tab}" tabindex="${id === tab ? 0 : -1}" data-tab="${id}">${l}${c[{ prov: "providers", acc: "accounts", har: "harnesses", prof: "profiles" }[id]] != null ? ` <span class="n">${c[{ prov: "providers", acc: "accounts", har: "harnesses", prof: "profiles" }[id]]}</span>` : ""}</button>`).join("")}</div>
    ${TABS.map(([id]) => `<section role="tabpanel" id="${TAB_PANEL_ID(id)}" aria-labelledby="t-${id}" ${id === tab ? "" : "hidden"}>${panels[id]}</section>`).join("")}
    <section class="box set-hist-narrow"><header><h2>History</h2><span class="sub">last 20</span></header>${historyList(data.history, now)}</section>
  </div></div>`;
  paintHistory();
  flashName = null;
}
function selectTab(id, focus) {
  tab = id; draw();
  if (focus) $(`#t-${id}`)?.focus();
}

function drawModels() {
  $("#a-models").innerHTML = allModelsRow("a-all", mlist) + mlist.map((m) => `<label><input type="checkbox" data-m="${esc(m.n)}" ${m.on ? "checked" : ""}>${esc(m.n)}<button type="button" class="star ${mfast === m.n ? "on" : ""}" data-star="${esc(m.n)}" aria-label="Fast model ${esc(m.n)}">★</button></label>`).join("")
    || `<div class="faint" style="padding:8px 10px;font-size:12.5px">No models yet: fetch or add by hand.</div>`;
  paintAll("a-all", mlist);
}
// Fills an All models row from its list: the tick, the indeterminate state and the "<on> of <all>" text.
function paintAll(id, models) {
  const row = $(`#${id}`); if (!row) return;
  const st = tickState(models);
  row.checked = st.checked; row.indeterminate = st.mixed;
  row.parentElement.querySelector(".all-text").textContent = st.text;
}
const sources = () => data.quota_sources || [];
const sourceOf = (id) => sources().find((s) => s.id === id);
// The Quota source select: the sources that fit the account kind, plus None.
function fillSources(selected) {
  $("#a-qsrc").innerHTML = `<option value="">None</option>` + sources().filter((s) => s.kind === kind)
    .map((s) => `<option value="${esc(s.id)}">${esc(s.label)}</option>`).join("");
  $("#a-qsrc").value = selected && sourceOf(selected)?.kind === kind ? selected : "";
}
// Minimum balance only for a balance source; Quota URL only for a source with a default URL.
function syncSource() {
  const src = sourceOf($("#a-qsrc").value);
  $("#a-minbal-f").hidden = src?.shape !== "balance";
  $("#a-minbal-u").textContent = editing?.usage?.balance?.unit || "";
  $("#a-qurl-f").hidden = !src?.default_url;
  $("#a-qurl").placeholder = quotaUrlPlaceholder(src, $("#a-url").value.trim()) || "";
}
function syncAccountForm() {
  const api = kind === "api";
  for (const el of document.querySelectorAll("#dlg-acc .api-only")) el.hidden = !api;
  for (const el of document.querySelectorAll("#dlg-acc .anth-only")) el.hidden = !api || $("#a-proto").value !== "anthropic-messages";
  $("#a-sec-l").textContent = api ? "API key" : "Token";
  $("#a-sec").placeholder = "leave empty to keep the current key";
  $("#a-fmsg").textContent = "";
  syncSource();
}
function openAccount(a) {
  editing = a; kind = a.kind;
  $("#dlg-acc-t").textContent = `Edit ${a.name}`;
  $("#a-name").value = a.name; $("#a-url").value = a.base_url || ""; $("#a-sec").value = ""; $("#a-err").textContent = "";
  $("#a-proto").value = a.protocol || "anthropic-messages"; $("#a-auth").value = a.auth_header || "bearer";
  for (const p of ["input", "output", "cache_read", "cache_write"]) $(`#a-p-${p}`).value = a.prices?.[p] ?? "";
  qPicked = false; fillSources(a.quota_source);
  $("#a-minbal").value = a.min_balance ?? ""; $("#a-qurl").value = a.quota_url || "";
  mlist = a.models.map((n) => ({ n, on: true })); mfast = a.fast_model; syncAccountForm(); drawModels();
  $("#dlg-acc").showModal(); $("#a-name").focus();
}
function accountForm() {
  return { kind, name: $("#a-name").value.trim(), protocol: kind === "api" ? $("#a-proto").value : null,
    auth_header: kind === "api" && $("#a-proto").value === "anthropic-messages" ? $("#a-auth").value : null,
    base_url: kind === "api" ? $("#a-url").value.trim() : null, secret: $("#a-sec").value,
    quota_source: $("#a-qsrc").value || null,
    min_balance: !$("#a-minbal-f").hidden && $("#a-minbal").value.trim() !== "" ? Number($("#a-minbal").value) : null,
    quota_url: !$("#a-qurl-f").hidden ? $("#a-qurl").value.trim() || null : null };
}
function pricesForm() {
  const prices = {};
  for (const p of ["input", "output", "cache_read", "cache_write"]) { const v = $(`#a-p-${p}`).value.trim(); if (v !== "") prices[p] = Number(v); }
  return prices;
}


async function saveAccountPage() {
  const f = accountForm(), form = { ...f, kind, prices: pricesForm(), editingName: editing.name,
    models: { keep: mlist.filter((m) => m.on).map((m) => m.n), fast: mfast } };
  try { await applyShow(await saveAccountAction(form, data)); }
  catch (e) { await applyShow(e.show); $("#a-err").textContent = e.message; return; }
  $("#dlg-acc").close(); flashName = f.name; draw(); toast("Saved");
}
async function fetchModelsPage() {
  const msg = $("#a-fmsg");
  const f = accountForm();
  if (f.secret || f.base_url !== (editing.base_url || "") && kind === "api") msg.textContent = "fetching with the saved settings…"; else msg.textContent = "fetching…";
  try {
    const models = await fetchAccountModels(editing.name);
    for (const n of models) if (!mlist.some((m) => m.n === n)) mlist.push({ n, on: false });
    msg.textContent = `${models.length} models found: tick the ones to keep`; drawModels();
  } catch (e) { msg.textContent = e.message; }
}
function askDelete(kindOf, name) {
  const c = deleteCheck(kindOf, name, data);
  pendingDel = { kind: kindOf, name };
  $("#del-t").textContent = c.title;
  $("#del-b").innerHTML = `<ul>${c.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>${c.blocked ? "" : "<p>This cannot be undone.</p>"}`;
  $("#del-ok").disabled = c.blocked;
  $("#dlg-del").showModal();
}
async function confirmDelete() {
  const { kind: k, name } = pendingDel; pendingDel = null;
  $("#dlg-del").close();
  try { await applyShow(await deleteThing(k, name)); toast(`Deleted ${k} ${name}`); }
  catch (e) { toast(e.message, true); }
}

function wizPaint() {
  const { step, provider } = wiz, isApi = provider.startsWith("api:"), fields = wizardFields(provider), body = $("#add-b");
  for (const s of document.querySelectorAll("#add-steps span")) s.classList.toggle("on", Number(s.dataset.s) <= step);
  $("#add-back").hidden = step !== 2; $("#add-next").textContent = step === 3 ? "Add connection" : "Next";
  $("#add-t").textContent = "Add connection";
  if (step === 1) body.innerHTML = `<p class="full">Which provider is this connection for?</p><div class="pick full">${wizardProviders(data.subscriptions).map((o) =>
    `<label class="${o.dis ? "dis" : ""}"><input type="radio" name="w-prov" value="${esc(o.id)}" ${o.id === provider ? "checked" : ""} ${o.dis ? "disabled" : ""}> ${esc(o.label)}<small>${esc(o.hint)}</small></label>`).join("")}</div>`;
  if (step === 2) body.innerHTML = `<div class="field full"><label for="w-name">Name</label><input id="w-name" autocomplete="off" value="${esc(wiz.name)}"></div>
    ${fields.connection ? `${isApi ? `<div class="field"><label for="w-pre">Preset</label><select id="w-pre">${wizPresets(provider).map((x) => `<option ${x === wiz.preset ? "selected" : ""}>${esc(x)}</option>`).join("")}</select><span class="hint">fills the base URL</span></div>
    <div class="field"><label for="w-url">Base URL</label><input id="w-url" value="${esc(wiz.url)}" placeholder="empty = api.anthropic.com (x-api-key only)"></div>` : ""}
    <div class="field full"><label for="w-qsrc">Quota source</label><select id="w-qsrc">${isApi ? `<option value="">None</option>` : ""}${sources().filter((s) => s.kind === (isApi ? "api" : "subscription")).map((s) => `<option value="${esc(s.id)}" ${s.id === wizardSource(wiz, sources()) ? "selected" : ""}>${esc(s.label)}</option>`).join("")}</select><span class="hint">where the board reads this connection's quota or balance</span></div>` : ""}
    <div class="field full"><label for="w-tok">${fields.keyLabel}</label><input id="w-tok" type="password" autocomplete="new-password" placeholder="${fields.keyHolder}"><span class="hint">Stored on the board, never shown again.</span></div>
    <p class="err full" id="w-err" role="alert"></p>`;
  if (step === 3) body.innerHTML = `<p class="full">Models this connection may run: tick the ones to keep.</p><div class="pick full">${allModelsRow("w-all", wiz.models)}${wiz.models.map((m) =>
    `<label><input type="checkbox" data-wm="${esc(m.n)}" ${m.on ? "checked" : ""}> <span class="mono">${esc(m.n)}</span></label>`).join("") || `<span class="faint">No models yet: fetch or add by hand.</span>`}</div>
    <p class="err full" id="w-err" role="alert">${esc(wiz.fetchErr || "")}</p>`;
  paintAll("w-all", wiz.models);
}

function openWizard(provider) {
  const sup = data.subscriptions.find((s) => s.id === provider);
  wiz = { step: 1, quota_source: undefined, provider: sup?.supported || provider.startsWith("api:") ? provider : "claude-subscription", name: "", preset: "", url: "", auth: "bearer", models: [], fetchErr: "", created: null };
  wizPaint(); $("#dlg-add").showModal();
}
function wizPickPreset(p) {
  wiz.preset = p;
  const v = PRESETS[p]; if (v) { wiz.url = v.url; wiz.auth = v.auth; }
}

async function wizNextPage() {
  const err = (m) => { $("#w-err").textContent = m; };
  try {
    if (wiz.step === 1) {
      wiz.provider = document.querySelector("input[name=w-prov]:checked")?.value || wiz.provider;
      await wizardNext(wiz, data);
      wizPaint();
    } else if (wiz.step === 2) {
      wiz.name = $("#w-name").value.trim();
      if (wizardFields(wiz.provider).connection) {
        if (wiz.provider.startsWith("api:")) wiz.url = $("#w-url").value.trim();
        wiz.quota_source = $("#w-qsrc").value || null;
      }
      const secret = $("#w-tok").value;
      await applyShow(await wizardNext(wiz, data, secret));
      wizPaint();
    } else {
      await applyShow(await wizardNext(wiz, data));
      $("#dlg-add").close(); flashName = wiz.created; draw(); toast("Connection added");
    }
  } catch (e) { await applyShow(e.show); err(e.message); }
}
function fillModels(selected) {
  const a = acc($("#p-acc").value);
  const list = modelOptions(a || null, data.accounts);
  $("#p-model").innerHTML = list.map((m) => `<option>${esc(m)}</option>`).join("");
  if (selected && list.includes(selected)) $("#p-model").value = selected;
}
// The Account select: the accounts the harness runs (failover first when it has a subscription), then the others disabled.
function fillPins(selected) {
  const harness = $("#p-h").value, opts = pinOptions(data.accounts, harness, data.harnesses);
  const left = data.accounts.filter((a) => !opts.some((o) => o.value === a.name));
  const label = HARNESS_LABELS[harness] || harness;
  $("#p-acc").innerHTML = opts.map((o) => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join("")
    + left.map((a) => `<option disabled>${esc(a.name)} · not runnable by ${esc(label)}</option>`).join("");
  const values = opts.map((o) => o.value);
  $("#p-acc").value = values.includes(selected) ? selected : values[0] ?? "";
}
// The Effort select: the chosen harness's efforts; one disabled "—" (medium, which the server ignores) when it takes none.
function fillEfforts(selected) {
  const efforts = data.harnesses[$("#p-h").value]?.efforts || [];
  $("#p-eff").innerHTML = efforts.length ? efforts.map((e) => `<option>${esc(e)}</option>`).join("") : `<option value="medium" disabled selected>—</option>`;
  $("#p-eff").disabled = !efforts.length;
  if (efforts.includes(selected)) $("#p-eff").value = selected;
  else if (efforts.includes("medium")) $("#p-eff").value = "medium";
}
function openProfile(p, level) {
  editingProf = p || null;
  $("#dlg-prof-t").textContent = p ? `Edit ${p.name}` : "Add profile";
  $("#p-name").value = p?.name || ""; $("#p-role").value = p?.role || "engineer"; $("#p-lv").value = p?.level || level || "medium";
  $("#p-offh").value = p?.off_hours || "";
  $("#p-h").innerHTML = harnessOptions(data.harnesses).map((o) => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join("");
  $("#p-h").value = p?.harness || "claudecode";
  fillEfforts(p?.effort); fillPins(p?.account); fillModels(p?.model);
  $("#p-err").textContent = ""; $("#dlg-prof").showModal(); $("#p-name").focus();
}

async function saveProfilePage() {
  const v = { name: $("#p-name").value.trim(), role: $("#p-role").value, harness: $("#p-h").value, model: $("#p-model").value, effort: $("#p-eff").value, level: $("#p-lv").value, off_hours: $("#p-offh").value.trim() || null, account: $("#p-acc").value || null };
  try { await applyShow(await saveProfileAction(v, { editingName: editingProf?.name || null })); }
  catch (e) { $("#p-err").textContent = e.message; return; }
  $("#dlg-prof").close(); flashName = v.name; draw(); toast("Saved");
}

let savedTimer;
async function saveSetting(key, value) {
  try {
    const out = await saveSettingAction(key, value);
    if (!out.accounts) { data.settings[key] = value; draw(); }
    else { await applyShow(out); }
  } catch (err) { toast(err.message, true); await load(); return; }
  const el = $("#saved"); if (!el) return;
  el.classList.add("show"); clearTimeout(savedTimer); savedTimer = setTimeout(() => el.classList.remove("show"), 1200);
}
// A new base URL preselects the source its host suggests, unless the user already picked one.
function wizSuggest() {
  if (wiz.qPicked || !$("#w-qsrc")) return;
  $("#w-qsrc").value = suggestSource($("#w-url").value.trim(), sources()) || "";
}
function accountSuggest() {
  if (!qPicked && !editing.quota_source) {
    const id = suggestSource($("#a-url").value.trim(), sources());
    if (id && sourceOf(id).kind === kind) $("#a-qsrc").value = id;
  }
  syncSource();
}
function onInput(e) {
  const t = e.target;
  if (t.id === "w-url") wizSuggest();
  else if (t.id === "a-url") accountSuggest();
  if (t.dataset?.range) { $("#o-quota_threshold").textContent = Number(t.value) >= 100 ? "off" : `${t.value}%`; $("#h-quota_threshold").textContent = squadHelp("quota_threshold", { quota_threshold: Number(t.value), quota_stop: data.settings.quota_stop }); }
}
async function onChange(e) {
  const t = e.target;
  try {
    if (t.dataset?.range) {
      await saveSetting(t.dataset.range, Number(t.value));
    } else if (t.dataset?.en) {
      const a = acc(t.dataset.en), last = !t.checked && a.kind === "subscription"
        && !data.accounts.some((x) => x !== a && x.kind === "subscription" && x.enabled && x.has_secret);
      await applyShow(await setAccountEnabled(a.name, t.checked));
      flashName = a.name; draw();
      if (last) toast("Turned off the last usable subscription: unpinned runs stop with quota", true);
      else toast(t.checked ? `${a.name} on` : `${a.name} off: the squad skips it`);
    } else if (t?.dataset?.pen) {
      await applyShow(await setProfileEnabled(t.dataset.pen, t.checked));
      flashName = t.dataset.pen; draw();
      toast(t.checked ? `${t.dataset.pen} on` : `${t.dataset.pen} off: the squad skips it`);
    } else if (t.id === "w-pre") { wiz.name = $("#w-name").value; wizPickPreset(t.value); $("#w-url").value = wiz.url; wizSuggest(); }
    else if (t.id === "a-proto") syncAccountForm();
    else if (t.id === "a-qsrc") { qPicked = true; syncSource(); }
    else if (t.id === "w-qsrc") { wiz.qPicked = true; }
    else if (t.id === "p-h") { fillEfforts($("#p-eff").value); fillPins($("#p-acc").value); fillModels(); }
    else if (t.id === "p-acc") fillModels();
    else if (t.id === "w-all") {
      for (const m of wiz.models) m.on = t.checked;
      for (const c of document.querySelectorAll("[data-wm]")) c.checked = t.checked;
      paintAll("w-all", wiz.models);
    } else if (t.id === "a-all") {
      for (const m of mlist) m.on = t.checked;
      for (const c of document.querySelectorAll("#a-models [data-m]")) c.checked = t.checked;
      paintAll("a-all", mlist);
    }
    else if (t.dataset?.wm) { wiz.models.find((x) => x.n === t.dataset.wm).on = t.checked; paintAll("w-all", wiz.models); }
    else if (t.dataset?.m) {
      const m = mlist.find((x) => x.n === t.dataset.m); m.on = t.checked;
      if (!m.on && mfast === m.n) { mfast = null; drawModels(); }
      paintAll("a-all", mlist);
    }
  } catch (err) { toast(err.message, true); await load(); }
}
async function onClick(e) {
  const go = e.target.closest("a[data-go]");
  if (go) { e.preventDefault(); selectTab(go.dataset.go, true); return; }
  const b = e.target.closest("button"); if (!b) return;
  try {
    if (b.dataset.tab) selectTab(b.dataset.tab);
    else if (b.dataset.step) {
      const [, , , min, max] = KEYS.find(([k]) => k === b.dataset.step);
      const v = Math.min(max ?? Infinity, Math.max(min, Number(data.settings[b.dataset.step]) + Number(b.dataset.d)));
      await saveSetting(b.dataset.step, v);
    } else if (b.dataset.pick) await saveSetting("account_pick", b.dataset.pick);
    else if (b.dataset.stop) await saveSetting("quota_stop", b.dataset.stop);
    else if (b.dataset.refresh) await saveSetting("quota_refresh_minutes", Number(b.dataset.refresh));
    else if (b.dataset.add) openWizard(b.dataset.add);
    else if (b.id === "add-next") await wizNextPage();
    else if (b.id === "add-back") { wiz.step = 1; wizPaint(); }
    else if (b.dataset.del) askDelete(b.dataset.del, b.dataset.name);
    else if (b.id === "del-ok") await confirmDelete();
    else if (b.dataset.addp) openProfile(null, b.dataset.addp);
    else if (b.dataset.ea) openAccount(acc(b.dataset.ea));
    else if (b.dataset.ep) openProfile(data.profiles.find((p) => p.name === b.dataset.ep));
    else if (b.dataset.close !== undefined) b.closest("dialog").close();
    else if (b.dataset.star) { mfast = mfast === b.dataset.star ? null : b.dataset.star; drawModels(); }
    else if (b.id === "a-maddb") {
      const n = $("#a-madd").value.trim();
      if (n && !mlist.some((m) => m.n === n)) { mlist.push({ n, on: true }); $("#a-madd").value = ""; drawModels(); }
    } else if (b.id === "a-fetch") await fetchModelsPage();
    else if (b.dataset.pmv) {
      const p = data.profiles.find((x) => x.name === b.dataset.pmv);
      const to = moveNeighbour(data.profiles, data.accounts, p, Number(b.dataset.d));
      await applyShow(await moveProfile(p.name, to.position));
      flashName = p.name; draw();
    } else if (b.dataset.mv) {
      const a = acc(b.dataset.mv), subs = data.accounts.filter((x) => x.kind === "subscription");
      await applyShow(await moveAccount(a.name, subs.indexOf(a) + 1 + Number(b.dataset.d)));
      flashName = a.name; draw();
    }
  } catch (err) { toast(err.message, true); }
}
function onKey(e) {
  const t = e.target.closest?.("[role=tab]");
  if (!t) return;
  const ids = TABS.map(([id]) => id), i = ids.indexOf(t.dataset.tab);
  const to = { ArrowRight: ids[(i + 1) % ids.length], ArrowLeft: ids[(i + ids.length - 1) % ids.length], Home: ids[0], End: ids[ids.length - 1] }[e.key];
  if (to) { e.preventDefault(); selectTab(to, true); }
}

let wired = false;
function wire() {
  if (wired) return;
  wired = true;
  document.body.insertAdjacentHTML("beforeend", DIALOGS);
  document.addEventListener("change", onChange);
  document.addEventListener("input", onInput);
  document.addEventListener("click", onClick);
  document.addEventListener("keydown", onKey);
  $("#f-acc").addEventListener("submit", (e) => { e.preventDefault(); saveAccountPage(); });
  $("#f-prof").addEventListener("submit", (e) => { e.preventDefault(); saveProfilePage(); });
  $("#f-add").addEventListener("submit", (e) => { e.preventDefault(); wizNextPage(); });
}

// Called by main.js on every render of the view and on each SSE `board` event (refresh = true).
export function showSettings(el, refresh) {
  const fresh = !el.querySelector(".set-wrap");
  host = el; wire();
  if (data && fresh) draw();
  // do not redraw under a field being typed in or a dialog being filled
  if ((fresh || refresh) && !el.contains(document.activeElement?.closest("input")) && !document.querySelector("dialog[open]")) {
    load(refresh).catch((e) => { if (!data) el.innerHTML = `<p class="muted" style="padding:20px">Could not load settings: ${esc(e.message)}</p>`; });
  }
}
