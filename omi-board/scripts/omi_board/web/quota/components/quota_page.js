// omi-board right rail's Quota tab: quota per account. quotaCard is pure (tested under node); showQuota is the DOM part.
import { TONE, accountStatus, ago, quotaView } from "../../settings/model/settings_model.js";
import { esc } from "../../shared/model/html.js";
import { loadQuota, probeAccount } from "../use-cases/probe.js";

export function quotaCard(a, nowMs) {
  const name = a.name, state = accountStatus(a, nowMs), v = quotaView(a, nowMs);
  if (!v) return { name, state, bars: null, note: a.kind === "subscription" ? "no quota source" : "per token", error: null };
  const u = a.usage || {}, error = a.last_error || null;
  const lines = [...v.lines];
  if (a.kind === "subscription" && u.observed_at) lines[lines.length - 1] += ` · squad ${u.squad?.five_hour ? `$${u.squad.five_hour.cost.toFixed(2)}` : "—"}`;
  return { name, state, bars: v.bars, note: lines.join(" · "), error };
}

function cardHtml(c, subscription, probing, error) {
  const bars = (c.bars || []).map((b) => `<div class="bar" ${b.resetLabel ? `title="resets ${esc(b.resetLabel)}"` : ""}><span>${b.label}</span><span class="t"><i style="width:${b.pct}%;--c:${TONE[b.tone]}"></i></span><b>${b.pct}%</b></div>`).join("");
  const probe = subscription ? `<button class="icon-btn" aria-label="Refresh quota of ${esc(c.name)}" data-probe="${esc(c.name)}"${probing ? " disabled" : ""}>⟳</button>` : "";
  return `<li class="qcard"><div class="qhead"><b>${esc(c.name)}</b><span class="chip" style="--c:${TONE[c.state.tone]}">${esc(c.state.label)}</span>${probe}</div>
    ${bars ? `<div class="bars">${bars}</div>` : ""}<div class="used">${esc(c.note)}</div>${error || c.error ? `<div class="error" style="color:var(--st-blocked)">${esc(error || c.error)}</div>` : ""}</li>`;
}

let seq = 0, lastShown = null;
const probing = new Set(), errors = new Map();

export async function showQuota(el, onData) {
  const mine = ++seq;
  try {
    const data = await loadQuota(), now = Date.now();
    if (mine !== seq) return null; // a newer fetch owns the rail
    // Same payload as last paint: leave the DOM alone (a beat-driven refresh every 30s
    // must not flicker the rail or re-enable a probe button while its probe runs).
    const shown = JSON.stringify(data);
    if (shown === lastShown && el.innerHTML) return data;   // unchanged: no repaint, no history repaint
    lastShown = shown;
    el.innerHTML = data.accounts.map((a) => cardHtml(quotaCard(a, now), !!a.quota_source, probing.has(a.name), errors.get(a.name))).join("") || `<li class="faint qmsg">No accounts.</li>`;
    el.onclick = async (e) => {
      const b = e.target.closest("[data-probe]"); if (!b || b.disabled) return;
      const name = b.dataset.probe;
      probing.add(name); errors.delete(name); b.disabled = true;
      const r = await probeAccount(name, data.csrf);
      if (!r.ok) errors.set(name, r.error);
      probing.delete(name);
      lastShown = null;   // the probe changed the payload: force the next paint
      await showQuota(el, onData);
    };
    onData?.(data);
    return data;
  } catch {
    if (mine === seq) el.innerHTML = `<li class="faint qmsg">Could not load quota</li>`;
    return null;
  }
}
