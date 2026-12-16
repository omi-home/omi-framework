// Quota API: fetch layer for the rail's quota reads and probes.
export async function loadSettings() {
  const res = await fetch("/api/settings");
  if (!res.ok) throw new Error(String(res.status));
  return res.json();
}

export async function probe(name, csrf) {
  let r;
  try {
    r = await fetch(`/api/settings/account/${encodeURIComponent(name)}/probe`, {
      method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: "{}" });
  } catch { throw new Error("Probe failed"); }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `Probe failed (${r.status})`);
  return r;
}
