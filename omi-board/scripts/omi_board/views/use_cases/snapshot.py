"""The board snapshot the web page and its live stream read."""
from datetime import datetime, timezone

from ..domain.agent_view import EVENT_LIMIT, agent
from ..ports import Ports


def _item_extra(p: Ports, row, stage_events) -> dict:
    key, item_id = row["key"], row["id"]
    data = p.items.item_dict(row)
    events = stage_events.get(item_id, [])
    trail, reworks = {}, {}
    for e in events:
        trail[e["new_value"]] = e["created_at"]
        if e["new_value"] == "fixing":
            reworks[e["old_value"]] = reworks.get(e["old_value"], 0) + 1
    entry = len(events) - 1   # the event that first entered this wait: skip waiting -> gate -> waiting round trips
    if data.get("stage") == "waiting":
        while (entry >= 2 and events[entry - 1]["old_value"] == "waiting" and events[entry - 1]["new_value"] == "gate" and events[entry - 2]["new_value"] == "waiting"
               and events[entry]["old_value"] == events[entry - 1]["new_value"]):
            entry -= 2
    first = events[entry] if events else None
    runs = p.runs.list_runs(key)
    t = p.runs.totals(key)
    last = runs[-1] if runs else None
    data.update(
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
