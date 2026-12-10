// omi-board right rail, top half: quota per account. quotaCard is pure (tested under node); showQuota is the DOM part.
import { TONE, accountStatus, ago, esc, usageBar } from "./settings.js";

const SOURCE = { run: "run", read: "read", endpoint: "endpoint" };

export function quotaCard(a, nowMs) {
  const name = a.name, state = accountStatus(a, nowMs);
  if (a.kind !== "subscription") return { name, state, bars: null, note: "per token", error: null };
  const u = a.usage || {}, error = a.last_error || null;
  if (!u.observed_at) return { name, state, bars: [], note: "unknown", error };
  const bars = [["5h", u.five_hour], ["7d", u.seven_day]]
    .map(([label, s]) => { const b = usageBar(s, nowMs); return b && { label, ...b }; }).filter(Boolean);
  const cost = u.squad?.five_hour ? `$${u.squad.five_hour.cost.toFixed(2)}` : "—";
  return { name, state, bars, note: `updated ${ago(u.observed_at, nowMs)} · from ${SOURCE[u.source || u.five_hour?.source || u.seven_day?.source] || "run"} · squad ${cost}`, error };
}

function cardHtml(c, subscription, probing, error) {
  const bars = (c.bars || []).map((b) => `<div class="bar" title="resets ${esc(b.resetLabel)}"><span>${b.label}</span><span class="t"><i style="width:${b.pct}%;--c:${TONE[b.tone]}"></i></span><b>${b.pct}%</b></div>`).join("");
  const probe = subscription ? `<button class="icon-btn" aria-label="Refresh quota of ${esc(c.name)}" data-probe="${esc(c.name)}"${probing ? " disabled" : ""}>⟳</button>` : "";
  return `<li class="qcard"><div class="qhead"><b>${esc(c.name)}</b><span class="chip" style="--c:${TONE[c.state.tone]}">${esc(c.state.label)}</span>${probe}</div>
    ${bars ? `<div class="bars">${bars}</div>` : ""}<div class="used">${esc(c.note)}</div>${error || c.error ? `<div class="error" style="color:var(--st-blocked)">${esc(error || c.error)}</div>` : ""}</li>`;
}

let seq = 0;
const probing = new Set(), errors = new Map();

export async function showQuota(el) {
  const mine = ++seq;
  try {
    const res = await fetch("/api/settings");
    if (!res.ok) throw new Error(String(res.status));
    const data = await res.json(), now = Date.now();
    if (mine !== seq) return; // a newer fetch owns the rail
    el.innerHTML = data.accounts.map((a) => cardHtml(quotaCard(a, now), a.kind === "subscription", probing.has(a.name), errors.get(a.name))).join("") || `<li class="faint qmsg">No accounts.</li>`;
    el.onclick = async (e) => {
      const b = e.target.closest("[data-probe]"); if (!b || b.disabled) return;
      const name = b.dataset.probe;
      probing.add(name); errors.delete(name); b.disabled = true;
      try {
        const r = await fetch(`/api/settings/account/${encodeURIComponent(name)}/probe`, {
          method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": data.csrf }, body: "{}" });
        if (!r.ok) errors.set(name, (await r.json().catch(() => ({}))).error || `Probe failed (${r.status})`);
      } catch { errors.set(name, "Probe failed"); }
      probing.delete(name);
      showQuota(el);
    };
  } catch {
    if (mine === seq) el.innerHTML = `<li class="faint qmsg">Could not load quota</li>`;
  }
}
