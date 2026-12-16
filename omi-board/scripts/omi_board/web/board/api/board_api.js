const getJson = async (url) => { const r = await fetch(url); if (!r.ok) throw new Error(r.status); return r.json(); };

export function fetchItem(key) {
  return getJson(`/api/item/${encodeURIComponent(key)}`);
}

export function fetchDoc(path, version = null) {
  return getJson(`/api/doc?path=${encodeURIComponent(path)}${version ? `&version=${encodeURIComponent(version)}` : ""}`);
}

export function fetchDocDiff(path) {
  return getJson(`/api/doc-diff?path=${encodeURIComponent(path)}`);
}

export function connectEvents(onBoard, onLive = null) {
  const es = new EventSource("/api/events");
  const dot = (on) => onLive?.(on);
  es.onopen = () => dot(true);
  es.onerror = () => dot(false);
  es.addEventListener("board", (e) => {
    dot(true);
    onBoard(JSON.parse(e.data));
  });
  return es;
}
