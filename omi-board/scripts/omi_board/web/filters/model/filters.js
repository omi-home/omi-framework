export const FILTER_VIEWS = {
  hierarchy: { fields: ["milestone", "kind", "status", "priority", "risk"], hideDone: true, store: "omi-board.hfilters" },
  kanban: { fields: ["milestone", "kind", "priority", "risk"], hideDone: false, store: "omi-board.kfilters" },
};

export function emptyFilter(view) {
  return { hideDone: false, ...Object.fromEntries(FILTER_VIEWS[view].fields.map((f) => [f, []])) };
}

export function isActive(filter) {
  return Object.values(filter).some((v) => (Array.isArray(v) ? v.length > 0 : v === true));
}

export function loadSaved(storage, view) {
  try {
    const v = JSON.parse(storage.getItem(FILTER_VIEWS[view].store));
    if (!Array.isArray(v)) return [];
    return v
      .filter((x) => x && typeof x.name === "string")
      .map((x) => {
        const status = x.filter?.status;
        if (!Array.isArray(status) || !status.includes("todo")) return x;
        const migrated = [...new Set(status.flatMap((s) => s === "todo" ? ["ready", "waiting"] : [s]))];
        return { ...x, filter: { ...x.filter, status: migrated } };
      });
  } catch {
    return [];
  }
}

function write(storage, view, list) {
  storage.setItem(FILTER_VIEWS[view].store, JSON.stringify(list));
}

export function saveFilter(storage, view, name, filter) {
  const list = loadSaved(storage, view);
  const i = list.findIndex((x) => x.name === name);
  if (i >= 0) list[i] = { name, filter };
  else list.push({ name, filter });
  write(storage, view, list);
}

export function deleteFilter(storage, view, name) {
  write(storage, view, loadSaved(storage, view).filter((x) => x.name !== name));
}

export function isDirty(saved, name, filter) {
  const s = name && saved.find((x) => x.name === name);
  const norm = (f) => JSON.stringify(Object.fromEntries(Object.entries(f).sort().map(([k, v]) => [k, Array.isArray(v) ? [...v].sort() : v])));
  return !!s && norm(s.filter) !== norm(filter);
}
