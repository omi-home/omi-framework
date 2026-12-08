// omi-board right rail, top half: quota per account. quotaCard is pure (tested under node); showQuota is the DOM part.
import { accountStatus, usageBar } from "./settings.js";

const TONE = { ok: "var(--st-done)", warn: "var(--st-progress)", bad: "var(--st-blocked)", off: "var(--st-todo)" };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function ago(iso, nowMs) {
  const m = Math.max(0, Math.round((nowMs - Date.parse(iso)) / 60e3));
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
}

export function quotaCard(a, nowMs) {
  const name = a.name, state = accountStatus(a, nowMs);
  if (a.kind !== "subscription") return { name, state, bars: null, note: "per token" };
  const u = a.usage || {};
  if (!u.observed_at) return { name, state, bars: [], note: "unknown" };
  const bars = [["5h", u.five_hour], ["7d", u.seven_day]]
    .map(([label, s]) => { const b = usageBar(s, nowMs); return b && { label, ...b }; }).filter(Boolean);
  const cost = u.squad?.five_hour ? `$${u.squad.five_hour.cost.toFixed(2)}` : "—";
  return { name, state, bars, note: `seen ${ago(u.observed_at, nowMs)} · squad ${cost}` };
}

function cardHtml(c, subscription) {
  const bars = (c.bars || []).map((b) => `<div class="bar" title="resets ${esc(b.resetLabel)}"><span>${b.label}</span><span class="t"><i style="width:${b.pct}%;--c:${TONE[b.tone]}"></i></span><b>${b.pct}%</b></div>`).join("");
  const probe = subscription ? `<button class="icon-btn" aria-label="Refresh quota of ${esc(c.name)}" data-probe="${esc(c.name)}">⟳</button>` : "";
  return `<li class="qcard"><div class="qhead"><b>${esc(c.name)}</b><span class="chip" style="--c:${TONE[c.state.tone]}">${esc(c.state.label)}</span>${probe}</div>
    ${bars ? `<div class="bars">${bars}</div>` : ""}<div class="used">${esc(c.note)}</div></li>`;
}

export async function showQuota(el) {
  try {
    const res = await fetch("/api/settings");
    if (!res.ok) throw new Error(String(res.status));
    const data = await res.json(), now = Date.now();
    el.innerHTML = data.accounts.map((a) => cardHtml(quotaCard(a, now), a.kind === "subscription")).join("") || `<li class="faint qmsg">No accounts.</li>`;
    el.onclick = async (e) => {
      const b = e.target.closest("[data-probe]"); if (!b) return;
      b.disabled = true;
      try {
        await fetch(`/api/settings/account/${encodeURIComponent(b.dataset.probe)}/probe`, {
          method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": data.csrf }, body: "{}" });
      } catch { /* the refetch below shows the real state */ }
      showQuota(el);
    };
  } catch {
    el.innerHTML = `<li class="faint qmsg">Could not load quota</li>`;
  }
}
