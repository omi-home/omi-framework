// Pure page logic for the feedback section. No DOM access.

const STATUS_ORDER = ["new", "planned", "done", "dismissed"];
const rank = (status) => { const i = STATUS_ORDER.indexOf(status); return i < 0 ? STATUS_ORDER.length : i; };
const number = (r) => Number(String(r.key).replace(/^\D+/, "")) || 0;

export function feedbackRows(reports, { status = "open", plugin = null, kind = null, text = "" } = {}) {
  const q = (text || "").toLowerCase();
  return reports
    .filter((r) =>
      (status === "open" ? r.status === "new" || r.status === "planned" : !status || r.status === status) &&
      (!plugin || r.plugin === plugin) &&
      (!kind || r.kind === kind) &&
      (!q || [r.key, r.title, r.plugin].some((v) => (v || "").toLowerCase().includes(q))))
    .sort((a, b) =>
      rank(a.status) - rank(b.status) ||
      Boolean(b.blocked) - Boolean(a.blocked) ||
      (b.seen || 0) - (a.seen || 0) ||
      (b.last_seen || "").localeCompare(a.last_seen || "") ||
      number(b) - number(a));
}

export function feedbackCounts(reports) {
  const count = (status) => reports.filter((r) => r.status === status).length;
  return {
    open: count("new") + count("planned"),
    new: count("new"), planned: count("planned"), done: count("done"), dismissed: count("dismissed"),
  };
}

export function feedbackPlugins(reports) {
  return [...new Set(reports.map((r) => r.plugin).filter(Boolean))].sort();
}
