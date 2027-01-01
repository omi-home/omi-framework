import json

from ...items.domain import catalog

_OFF_HINT = ("{name} is off until it has models and is enabled: "
             "account models {name} --add <model>, then account edit {name} --enable")
_WINDOWS = ("five_hour", "seven_day", "hourly", "weekly", "monthly")


def _table(rows: list[dict]) -> str:
    if not rows:
        return "(no items)"
    cols = ("key", "status", "stage", "level", "kind", "title")
    shown = {"title": lambda r: catalog.tagged(r["kind"], r["title"]), "level": lambda r: r["effective_level"],
             "status": catalog.shown_status}
    cells = [[str((shown[c](r) if c in shown else r[c]) or "-") for c in cols] for r in rows]
    widths = [max(len(c.upper()), *(len(row[i]) for row in cells)) for i, c in enumerate(cols)]
    lines = ["  ".join(c.upper().ljust(w) for c, w in zip(cols, widths)).rstrip()]
    lines += ["  ".join(v.ljust(w) for v, w in zip(row, widths)).rstrip() for row in cells]
    return "\n".join(lines)


_PARENT_KINDS = ("epic",) + catalog.EPIC_CHILD_KINDS


def _review_wait(item: dict):
    if item.get("status") != "in_review" or item.get("kind") not in _PARENT_KINDS or not item.get("has_plan"):
        return None
    review = item.get("plan_review")
    if not review:
        return "plan review to come"
    if review.get("state") == "running":
        return "plan review running"
    if review.get("state") == "open":
        return f"plan review: {review.get('findings') or 0} open findings"
    return "waits for quality control"


def _show_text(data: dict) -> str:
    shown = {**data, "status": catalog.shown_status(data)} if "status" in data else data
    lines = [f"{name}: {json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value}"
             for name, value in shown.items()]
    if data.get("waits_for"):
        lines.append("waiting for: " + ", ".join(data["waits_for"]))
    review = _review_wait(data)
    if review:
        lines.append(review)
    return "\n".join(lines)


def _changed(key, changed):
    return {"key": key, "changed": changed}, f"{key}: {', '.join(changed) or 'no change'}"


def _milestone_text(m):
    return f"{m['name']}  {m['state']}  due {m['due_date'] or '-'}  open {m['open_items']}  done {m['done_items']}"


def _finding_line(f):
    lines = f"L{f['line_start']}" + (f"-{f['line_end']}" if f["line_end"] else "")
    return f"{f['key']}  {f['status']}  {f['severity']}  {f['repo'] or '.'}/{f['file']}:{lines}  {f['text']}"


def _findings_out(data):
    return data, "\n".join(_finding_line(f) for f in data) or "(no findings)"


def _keys_out(keys):
    return {"keys": keys}, ", ".join(keys) or "(none)"


def _account_line(a):
    where = f"priority {a['priority']}" if a["kind"] == "subscription" else f"{a['protocol']} {a['base_url'] or '-'}"
    state = ("enabled" if a["enabled"] else "disabled") + (f", resting until {a['resting_until']}"
                                                           if a["resting_until"] else "")
    return (f"{a['name']}  {a['kind']}  {where}  secret {a['secret_hint'] or '-'}  {state}  "
            f"models {', '.join(a['models']) or '-'}" + (f" (fast {a['fast_model']})" if a["fast_model"] else "")
            + (f"  no quota source: squad-config account edit {a['name']} --quota-source {a['suggested_source']}"
               if a.get("suggested_source") else ""))


def _profile_line(p):
    return (f"{p['name']}  {p['role']}  {p['level']} #{p['position']}  {p['harness']}  {p['model']}  {p['effort']}  "
            f"account {p['account'] or '-'}" + (f"  off hours {p['off_hours']}" if p.get("off_hours") else "")
            + ("" if p["enabled"] else "  off"))


def _account_out(a):
    return a, _account_line(a)


def _usage_text(name, usage) -> str:
    parts = []
    for window in _WINDOWS:
        sample = usage.get(window)
        if sample is not None:
            parts.append(f"{window} {round(sample['utilization'] * 100)}% resets {sample['resets_at']}")
    balance = usage.get("balance")
    if balance is not None:
        text = f"balance {balance['amount']} {balance['unit']}"
        if balance.get("expires_at"):
            text += f" expires {balance['expires_at']}"
        parts.append(text)
    return f"{name}: {', '.join(parts) if parts else 'unknown'}"
