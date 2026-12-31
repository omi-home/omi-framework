// Pure page logic for the quality control chore's steps. No DOM access.

import { isStopped, modelOf, waitsForSlot } from "./board.js";

export const QC_LABEL = "quality-control";

export const QC_STEPS = [["prepare", "Prepare"], ["check", "Check"], ["result", "Result"]];

export const QC_ICON = {
  prepare: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2"><path d="M8 2v4M8 14v-4M2 8h4M14 8h-4"/></svg>',
  check: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2"><circle cx="7" cy="7" r="4"/><path d="M10 10l3.5 3.5"/></svg>',
  result: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 14V2.5h8l-2 3 2 3H4"/></svg>',
};

export const isQuality = (item) => item?.kind === "chore" && (item.labels || []).includes(QC_LABEL);

export const qualityStarted = (item) => {
  const at = item?.agents?.quality?.at;
  return Boolean(at && (!item.stage_since || at >= item.stage_since));
};

export const qualityCount = (item) => {
  const live = item?.live;
  if (!live || typeof live.done !== "number" || typeof live.total !== "number" || live.total <= 0) return null;
  return { done: live.done, total: live.total };
};

export function qualitySteps(item, nowMs) {
  const started = qualityStarted(item);
  const cur = item.status === "done" ? QC_STEPS.length : started || item.stage === "review" ? 1 : 0;
  const stopped = isStopped(item, nowMs);
  const slotWait = !stopped && !item.queued && waitsForSlot(item, nowMs);
  const qa = item.agents?.quality;
  const count = qualityCount(item);
  return QC_STEPS.map(([id, label], i) => {
    const isCur = i === cur;
    const state = i < cur ? "done" : i > cur ? "todo"
      : isCur && item.status === "blocked" ? "fail"
      : isCur && stopped ? "stopped"
      : isCur && slotWait ? "wait" : "now";
    const step = {
      id, label, agent: "", profile: "", model: "", harness: "", account: "", duration: "",
      sentBack: 0, state,
    };
    if (id === "check") {
      step.count = count;
      if (started && qa) {
        step.agent = qa.slot || "";
        step.profile = qa.profile || "";
        step.model = modelOf(qa);
        step.harness = qa.harness || "";
        step.account = qa.account || "";
      }
    }
    return step;
  });
}
