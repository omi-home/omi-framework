// Settings API: the only fetch layer for /api/settings (CSRF token kept here).
let csrf = "";

export async function load() {
  const res = await fetch("/api/settings");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();
  csrf = data.csrf;
  return data;
}

export async function call(method, path, body) {
  const res = await fetch(path, { method, headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: JSON.stringify(body || {}) });
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
  return out;
}

// Answers the new show payload (the page keeps its csrf token).
export async function write(method, path, body) {
  const out = await call(method, path, body);
  return out;
}

export async function fetchModels(name) {
  const out = await call("POST", `/api/settings/account/${encodeURIComponent(name)}/fetch-models`);
  return out.models;
}
