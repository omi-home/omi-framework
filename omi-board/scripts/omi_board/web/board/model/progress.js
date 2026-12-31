const ORDER = ["blocked", "in_progress", "in_review", "in_qc", "waiting", "ready", "done"];

export function progress(item, items) {
  const kids = items.filter((x) => x.parent === item.key && x.status !== "cancelled");
  const done = kids.filter((x) => x.status === "done").length;
  const part = kids.filter((x) => ["in_progress", "in_review", "in_qc"].includes(x.status)).length;
  const all = kids.length;
  if (item.kind === "epic" || !item.has_plan) return { done, part, all, review: null, qc: null };
  const state = item.plan_review?.state;
  let review = "";
  let qc = "";
  if (item.status === "done") {
    review = "ok";
    qc = "ok";
  } else if (item.status === "in_qc") {
    review = "ok";
    qc = "now";
  } else if (item.status === "in_review") {
    if (state === "clean") review = "ok";
    else if (state === "running" || state === "open") review = "now";
  }
  return { done, part, all, review, qc };
}

export function why(item, items) {
  const waits = item.waits_for || [];
  if (item.status === "todo" && waits.length) {
    const byKey = new Map(items.map((x) => [x.key, x]));
    const shown = (x) => x.status === "todo" ? ((x.waits_for || []).length ? "waiting" : "ready") : x.status;
    const names = waits.map((k) => {
      const d = byKey.get(k);
      const s = d ? shown(d) : null;
      return s ? `${k} (${LABEL[s] || s})` : k;
    });
    return [["Waits for", names.join(", ")]];
  }
  const kids = items.filter((x) => x.parent === item.key && x.status !== "cancelled");
  if (item.status === "in_review" || item.status === "in_qc" || item.status === "done") {
    const p = progress(item, items);
    const rows = [["Tasks", `${p.done} of ${p.all} done`]];
    const state = item.plan_review?.state;
    if (item.status === "done") {
      rows.push(["Plan review", "finished"], ["QC", "passed"]);
    } else if (item.status === "in_qc") {
      rows.push(["Plan review", "finished"], ["QC", "running"]);
    } else if (state === "open") {
      rows.push(["Plan review", `${item.plan_review.findings} open findings`], ["QC", "to come"]);
    } else if (state === "clean") {
      rows.push(["Plan review", "finished"], ["QC", "waits for quality control"]);
    } else if (state === "running") {
      rows.push(["Plan review", "running"], ["QC", "to come"]);
    } else {
      rows.push(["Plan review", "to come"], ["QC", "to come"]);
    }
    return rows;
  }
  if (kids.length) {
    const counts = {};
    for (const x of kids) {
      const label = x.status === "todo"
        ? ((x.waits_for || []).length ? "waiting" : "ready")
        : x.status;
      counts[label] = (counts[label] || 0) + 1;
    }
    return ORDER
      .filter((s) => counts[s])
      .map((s) => [LABEL[s] || s, String(counts[s])]);
  }
  return [];
}

const LABEL = {
  blocked: "Blocked",
  in_progress: "In progress",
  in_review: "In review",
  in_qc: "In QC",
  waiting: "Waiting",
  ready: "Ready",
  done: "Done",
};
