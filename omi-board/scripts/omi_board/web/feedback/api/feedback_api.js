const getJson = async (url) => { const r = await fetch(url); if (!r.ok) throw new Error(r.status); return r.json(); };

export function fetchFeedback(key) {
  return getJson(`/api/feedback/${encodeURIComponent(key)}`);
}
