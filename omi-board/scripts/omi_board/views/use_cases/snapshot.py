"""The board snapshot the web page and its live stream read."""
from datetime import datetime, timezone

from ..domain.agent_view import EVENT_LIMIT, agent
from ..ports import Ports


def _before_wait(events, idx):
    """(index, event) of the first entry to the wait ending at idx (always a waiting event),
    skipping waiting -> gate -> waiting round trips."""
    while (idx >= 2 and events[idx - 1]["old_value"] == "waiting" and events[idx - 1]["new_value"] == "gate"
           and events[idx - 2]["new_value"] == "waiting" and events[idx]["old_value"] == events[idx - 1]["new_value"]):
        idx -= 2
    return idx, events[idx]


def _is_recheck(events, idx) -> bool:
    return events[idx]["new_value"] == "gate" and events[idx]["old_value"] == "merging"


def _item_extra(p: Ports, row, stage_events) -> dict:
    key, item_id = row["key"], row["id"]
    data = p.items.item_dict(row)
    events = stage_events.get(item_id, [])
    trail, reworks = {}, {}
    for i, e in enumerate(events):
        entering_recheck = _is_recheck(events, i)
        # The stage before a gate entered from merging is the merge itself.
        if e["new_value"] == "fixing" and i > 0 and _is_recheck(events, i - 1):
            reworks["merging"] = reworks.get("merging", 0) + 1
        elif e["new_value"] == "fixing":
            under = e["old_value"]
            if under == "waiting" and i > 0:
                under = _before_wait(events, i - 1)[1]["old_value"]
            reworks[under] = reworks.get(under, 0) + 1
        leaving_recheck = e["old_value"] == "gate" and i > 0 and _is_recheck(events, i - 1)
        if not entering_recheck and not leaving_recheck:
            trail[e["new_value"]] = e["created_at"]
    entry = len(events) - 1   # the event that first entered this wait: skip waiting -> gate -> waiting round trips
    if data.get("stage") == "waiting" and events:
        entry, first_event = _before_wait(events, entry)
        first = first_event
    else:
        first = events[entry] if events else None
    rechecking = False
    if events:
        if data.get("stage") == "gate" and _is_recheck(events, len(events) - 1):
            rechecking = True
        elif data.get("stage") == "waiting" and first is not None and first["old_value"] == "gate":
            # The wait starts at a gate; that gate was a re-check if entered from merging.
            gate_idx = entry - 1
            if gate_idx >= 0 and _is_recheck(events, gate_idx):
                rechecking = True
    queued = any(q["key"] == key and q["state"] == "queued" for q in p.coordination.queue_list())
    runs = p.runs.list_runs(key)
    t = p.runs.totals(key)
    last = runs[-1] if runs else None
    data.update(
        rechecking=rechecking, queued=queued,
        stage_since=first["created_at"] if first else None,
        stage_before=first["old_value"] if first and data.get("stage") == "waiting" else None,
        cost_usd=t["cost_usd"], runs=t["runs"],
        last_run={"slot": last["slot"], "outcome": last["outcome"], "model": last["model"], "at": last["at"]}
        if last else None,
        open_findings=p.views.open_findings_count(item_id),
        trail=trail, reworks=reworks,
        agents={"engineer": agent(runs, "eng"), "review": agent(runs, "rev")})
    return data


def _unhandled_findings(p: Ports) -> list[dict]:
    created = p.views.finding_created_at()
    return [{k: f[k] for k in ("key", "status", "severity", "repo", "file", "line_start", "line_end", "text",
                               "found_in", "fixed_by")} | {"created_at": created[f["key"]]}
            for f in p.findings.list_findings() if f["status"] in ("open", "planned")]


def snapshot(p: Ports) -> dict:
    stage_events = p.views.stage_events()
    now = datetime.now(timezone.utc)
    today = p.views.today_cost_usd(now.strftime("%Y-%m-%d"))
    return {
        "project": p.views.project_name(),
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "milestones": p.milestones.list_milestones(),
        "items": [_item_extra(p, r, stage_events) for r in p.items.list_items()],
        "locks": p.coordination.locks(),
        "queue": p.coordination.queue_list(),
        "findings": _unhandled_findings(p),
        "documents": p.documents.list_docs(),
        "events": p.views.recent_events(EVENT_LIMIT),
        "totals": {**p.runs.totals(None), "today_cost_usd": round(today, 6)},
    }
