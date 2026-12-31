// omi-board right rail's Quota tab: quota per account. quotaCard is pure (tested under node); showQuota is the DOM part.
import { accountStatus, quotaView } from "../../settings/model/settings_model.js";
import { quotaRows } from "../../settings/components/quota_rows.js";
import { esc } from "../../shared/model/html.js";
import { loadQuota, probeAccount } from "../use-cases/probe.js";

const shortAge = (iso, nowMs) => {
  const m = Math.max(0, Math.round((nowMs - Date.parse(iso)) / 60e3));
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h}h` : `${Math.floor(h / 24)}d`;
};

const dotClass = (tone) => tone === "ok" ? "ok" : tone === "warn" ? "rest" : tone === "off" ? "off" : "fail";

export function quotaCard(a, nowMs) {
  const name = a.name, state = accountStatus(a, nowMs), v = quotaView(a, nowMs);
  const u = a.usage || {}, age = u.observed_at ? shortAge(u.observed_at, nowMs) : "";
  if (!v) return { name, state, bars: null, lines: [], text: a.kind === "subscription" ? "no quota source" : "per token",
    tip: "no quota to read", age, error: a.last_error || null, probe: !!a.quota_source };
  const cost = u.squad?.five_hour?.cost;
  const squad = cost != null ? `squad $${cost.toFixed(2)} in 5h` : null;
  return { name, state, bars: v.bars, lines: v.lines, text: v.lines[0] || "",
    tip: [...v.lines, ...(squad ? [squad] : [])].join(" · "), age, error: a.last_error || null, probe: !!a.quota_source };
}

function cardHtml(c, probing, error) {
  const err = error || c.error, dot = err && c.state.tone === "ok" ? "fail" : dotClass(c.state.tone);
  const probe = c.probe ? `<button class="icon-btn" aria-label="Refresh quota of ${esc(c.name)}" data-probe="${esc(c.name)}"${c.age ? ` title="updated ${esc(c.age)} ago"` : ""}${probing ? " disabled" : ""}>⟳</button>` : "";
  const state = c.state.label !== "ready" && c.state.tone !== "off" ? `<div class="qstate ${dotClass(c.state.tone)}">${esc(c.state.label)}</div>` : "";
  return `<li class="qacc"><div class="qh"><i class="dot ${dot}" title="${esc(err || c.state.label)}"></i><b title="${esc(c.tip)}">${esc(c.name)}</b><span class="qage">${esc(c.age)}</span>${probe}</div>${quotaRows(c.bars)}${state}${err ? `<div class="qstate fail">${esc(err)}</div>` : ""}</li>`;
}

function offHtml(c) {
  const used = (c.bars?.find((b) => b.label === "Used") || c.bars?.[0])?.pct;
  const tip = [used != null ? `${used}% used` : null, ...c.lines.slice(1), c.error].filter(Boolean).join(", ") || "no quota to read";
  return `<div title="${esc(tip)}"><i class="dot off"></i><b>${esc(c.name)}</b><span>${esc(c.text)}</span></div>`;
}

let seq = 0;
const probing = new Set(), errors = new Map();

export async function showQuota(el, onData) {
  const mine = ++seq;
  try {
    const data = await loadQuota(), now = Date.now();
    if (mine !== seq) return null; // a newer fetch owns the rail
    const cards = data.accounts.map((a) => quotaCard(a, now));
    const on = cards.filter((c) => c.state.tone !== "off"), off = cards.filter((c) => c.state.tone === "off");
    const html = on.map((c) => cardHtml(c, probing.has(c.name), errors.get(c.name))).join("")
      + (off.length ? `<li class="qoff">${off.map(offHtml).join("")}</li>` : "");
    el.innerHTML = html || `<li class="faint qmsg">No accounts.</li>`;
    el.onclick = async (e) => {
      const b = e.target.closest("[data-probe]"); if (!b || b.disabled) return;
      const name = b.dataset.probe;
      probing.add(name); errors.delete(name); b.disabled = true;
      const r = await probeAccount(name, data.csrf);
      if (!r.ok) errors.set(name, r.error);
      probing.delete(name);
      await showQuota(el, onData);
    };
    onData?.(data);
    return data;
  } catch {
    if (mine === seq) el.innerHTML = `<li class="faint qmsg">Could not load quota</li>`;
    return null;
  }
}
