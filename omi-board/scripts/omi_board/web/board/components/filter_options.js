import { esc } from "../../shared/model/html.js";
import { KIND_TAG, STATUS_LABEL } from "../model/labels.js";

export function filterOptions(view, snap) {
  const kinds = view === "hierarchy" ? Object.keys(KIND_TAG) : ["task", "bug", "chore"];
  return {
    milestone: (snap.milestones || []).map((m) => m.name),
    kind: kinds.map((k) => [k, KIND_TAG[k]]),
    status: ["ready", "waiting", "in_progress", "in_review", "in_qc", "blocked", "done", "cancelled"].map((s) => [s, STATUS_LABEL[s]]),
    priority: ["p0", "p1", "p2", "p3"], risk: ["high", "medium", "low"],
  };
}

export function repoOptionsHtml(items, current) {
  const uniq = (f) => [...new Set(items.map(f).filter(Boolean))].sort();
  const values = uniq((x) => x.repo);
  return `<option value="">All repos</option>` +
    values.map((v) => `<option ${v === current ? "selected" : ""} value="${esc(v)}">${esc(v)}</option>`).join("");
}
