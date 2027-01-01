import { isGroup, TASK_KINDS } from "./board.js";

export const ICON = {
  epic: '<svg class="i" viewBox="0 0 24 24"><path d="m3 20 6.5-11 4 6.5 2.5-4 5 8.5z"/><path d="M9.5 9V3l4 2-4 2"/></svg>',
  nfr: '<svg class="i" viewBox="0 0 24 24"><path d="M4 18a8 8 0 1 1 16 0"/><path d="m12 18 4-5"/></svg>',
  change: '<svg class="i" viewBox="0 0 24 24"><path d="M4 8h15l-3.5-3.5M20 16H5l3.5 3.5"/></svg>',
  chev: '<svg class="i" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>',
  feature: '<svg class="i" viewBox="0 0 24 24"><path d="m12 2 9 5-9 5-9-5 9-5z"/><path d="m3 12 9 5 9-5"/><path d="m3 17 9 5 9-5"/></svg>',
  task: '<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.5 2.5 4.5-5"/></svg>',
  bug: '<svg class="i" viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="13" rx="5"/><path d="M12 7V4M7 12H3m18 0h-4M5 6l3 3m11-3-3 3M5 19l3-3m11 3-3-3"/></svg>',
  chore: '<svg class="i" viewBox="0 0 24 24"><path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.5-2.5z"/></svg>',
  search: '<svg class="i" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/></svg>',
  clock: '<svg class="i" viewBox="0 0 24 24" style="width:13px;height:13px"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  flag: '<svg class="i" viewBox="0 0 24 24" style="width:13px;height:13px"><path d="M5 21V4h11l-1.5 4L16 12H5"/></svg>',
  close: '<svg class="i" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>',
  hier: '<svg class="i" viewBox="0 0 24 24"><path d="M4 5h8M8 12h12M8 19h12M4 5v14"/></svg>',
  doc: '<svg class="i" viewBox="0 0 24 24"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/></svg>',
  gear: '<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9 7 7M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1"/></svg>',
  kanban: '<svg class="i" viewBox="0 0 24 24"><rect x="3" y="4" width="5" height="16" rx="1.5"/><rect x="10" y="4" width="5" height="10" rx="1.5"/><rect x="17" y="4" width="4" height="13" rx="1.5"/></svg>',
};
export const STEP_ICON = {
  ready: '<svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/></svg>',
  running: '<svg class="i" viewBox="0 0 24 24"><path d="m8 7-5 5 5 5M16 7l5 5-5 5"/></svg>',
  gate: '<svg class="i" viewBox="0 0 24 24"><path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6l-8-3z"/></svg>',
  review: '<svg class="i" viewBox="0 0 24 24"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  merging: '<svg class="i" viewBox="0 0 24 24"><circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="12" r="2.5"/><path d="M6 8.5v7M8 7c5 0 7 2 7.5 3"/></svg>',
  done: '<svg class="i" viewBox="0 0 24 24"><path d="m5 12 4.5 4.5L19 7"/></svg>',
};
// Kinds in display order with their tags (titles are stored without one). Containers group work; leaves are worked.
export const KIND_TAG = { epic: "Epic", feature: "FR", nfr: "NFR", change: "CR", task: "Task", bug: "Bug", chore: "Chore" };

export const isLeaf = (x) => TASK_KINDS.includes(x.kind) && !isGroup(x);
export const STATUS_LABEL = { todo: "Todo", ready: "Ready", waiting: "Waiting", in_progress: "In progress", in_review: "In review", in_qc: "In QC", done: "Done", blocked: "Blocked", cancelled: "Cancelled" };
export const STATUS_VAR = { todo: "todo", ready: "ready", waiting: "dep", in_progress: "progress", in_review: "review", in_qc: "qc", done: "done", blocked: "blocked", cancelled: "cancelled" };
export const STAGE_STATUS = { ready: "todo", running: "in_progress", fixing: "in_progress", gate: "in_review", review: "in_review", merging: "in_review", done: "done" };
export const STEP_COLOR = { running: "var(--st-progress)", gate: "var(--accent)", review: "var(--st-review)", merging: "var(--st-done)" };

export const shownStatus = (item) => item.status === "todo"
  ? ((item.waits_for || []).length ? "waiting" : "ready")
  : item.status;

export const DOC_STATUS = ["draft", "approved", "superseded"];
export const DOC_KIND = ["spec", "plan", "design"];
export const SEVERITIES = ["risk", "nit", "q"];
