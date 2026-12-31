"""The board snapshot the web page and its live stream read."""
import re
from datetime import datetime, timezone

from ...field_feedback.domain.report_form import sections
from ..domain.agent_view import EVENT_LIMIT, agent
from ..ports import Ports

_DAY = re.compile(r"^-\s+(\d{4}-\d{2}-\d{2})\b", re.M)


def _before_wait(events, idx):
    """(index, event) of the first entry to the wait ending at idx (always a waiting event),
    skipping waiting -> gate -> waiting round trips."""
    while (idx >= 2 and events[idx - 1]["old_value"] == "waiting" and events[idx - 1]["new_value"] == "gate"
           and events[idx - 2]["new_value"] == "waiting" and events[idx]["old_value"] == events[idx - 1]["new_value"]):
        idx -= 2
    return idx, events[idx]


def _is_recheck(events, idx) -> bool:
    return events[idx]["new_value"] == "gate" and events[idx]["old_value"] == "merging"


def _rework_stage(events, i) -> str:
    """The stage a `fixing` event at index i is sent back from."""
    if i > 0 and _is_recheck(events, i - 1):
        return "merging"
    if events[i]["old_value"] == "waiting":
        wait_idx, first_wait = _before_wait(events, i - 1)
        # A wait entered from a re-check gate was still merging.
        if first_wait["old_value"] == "gate" and wait_idx > 0 and _is_recheck(events, wait_idx - 1):
            return "merging"
        return first_wait["old_value"]
    return events[i]["old_value"]


def _item_extra(p: Ports, row, stage_events, queued_keys, signs, waits) -> dict:
    key, item_id = row["key"], row["id"]
    data = p.items.item_dict(row, waits=waits)
    events = stage_events.get(item_id, [])
    trail, reworks = {}, {}
    for i, e in enumerate(events):
        if e["new_value"] == "fixing":
            under = _rework_stage(events, i)
            reworks[under] = reworks.get(under, 0) + 1
        # Leave out only the re-check gate and the return to merging after it.
        if _is_recheck(events, i):
            continue
        if e["new_value"] == "merging" and i > 0 and _is_recheck(events, i - 1):
            continue
        trail[e["new_value"]] = e["created_at"]
    entry = len(events) - 1   # the event that first entered this wait: skip waiting -> gate -> waiting round trips
    if data.get("stage") == "waiting" and events:
        entry, first = _before_wait(events, entry)
    else:
        first = events[entry] if events else None
    rechecking = bool(events) and (
        (data.get("stage") == "gate" and _is_recheck(events, len(events) - 1))
        or (data.get("stage") == "waiting" and entry > 0 and _is_recheck(events, entry - 1)))
    queued = key in queued_keys
    runs = p.runs.list_runs(key)
    t = p.runs.totals(key)
    last = runs[-1] if runs else None
    data.update(
        rechecking=rechecking, queued=queued, live=signs.get(key),
        stage_since=first["created_at"] if first else None,
        stage_before=first["old_value"] if first and data.get("stage") == "waiting" else None,
        cost_usd=t["cost_usd"], runs=t["runs"],
        last_run={"slot": last["slot"], "outcome": last["outcome"], "model": last["model"], "at": last["at"]}
        if last else None,
        open_findings=p.views.open_findings_count(item_id),
        trail=trail, reworks=reworks,
        agents={"engineer": agent(runs, "eng"), "review": agent(runs, "rev"),
                "quality": agent(runs, "quality-control-engineer")})
    return data


def _unhandled_findings(p: Ports) -> list[dict]:
    created = p.views.finding_created_at()
    return [{k: f[k] for k in ("key", "status", "severity", "repo", "file", "line_start", "line_end", "text",
                               "found_in", "fixed_by")} | {"created_at": created[f["key"]]}
            for f in p.findings.list_findings() if f["status"] in ("open", "planned")]


def _last_seen(r: dict) -> str:
    span = next(((start, end) for heading, start, end in reversed(sections(r["body"]))
                 if heading.lower() == "occurrences"), None)
    if span is not None:
        dates = _DAY.findall(r["body"][span[0]:span[1]])
        if dates:
            return max(dates)
    return r["created_at"][:10]


def _feedback_rows(p: Ports) -> list[dict]:
    return [{k: v for k, v in r.items() if k != "body"} | {"last_seen": _last_seen(r)}
            for r in p.feedback.list_reports()]


def snapshot(p: Ports) -> dict:
    waits = p.items.waits_for()
    stage_events = p.views.stage_events()
    signs = p.coordination.live_signs()
    queue = p.coordination.queue_list()
    queued_keys = {q["key"] for q in queue if q["state"] == "queued"}
    now = datetime.now(timezone.utc)
    today = p.views.today_cost_usd(now.strftime("%Y-%m-%d"))
    return {
        "project": p.views.project_name(),
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "milestones": p.milestones.list_milestones(),
        "items": [_item_extra(p, r, stage_events, queued_keys, signs, waits) for r in p.items.list_items()],
        "locks": p.coordination.locks(),
        "queue": queue,
        "findings": _unhandled_findings(p),
        "feedback": _feedback_rows(p),
        "documents": p.documents.list_docs(),
        "events": p.views.recent_events(EVENT_LIMIT),
        "totals": {**p.runs.totals(None), "today_cost_usd": round(today, 6)},
    }
