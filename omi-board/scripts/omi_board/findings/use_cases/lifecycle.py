from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def _set_status(p: Ports, row, status: str, actor: str, **fields) -> None:
    p.findings.set_status(row["id"], status, **fields)
    item_id = fields.get("fixed_by_item_id") or row["fixed_by_item_id"]
    if item_id:
        p.items.log_event(item_id, actor, "finding", f"{row['key']} {row['status']}", f"{row['key']} {status}")


def plan(p: Ports, finding_keys: list[str], item_key: str, actor) -> list[str]:
    item = p.items.get_item(item_key)
    rows = [p.findings.require(k) for k in finding_keys]
    not_open = [f"{r['key']} ({r['status']})" for r in rows if r["status"] != "open"]
    if not_open:
        raise BoardError(f"not open: {', '.join(not_open)}")
    for r in rows:
        _set_status(p, r, "planned", actor, fixed_by_item_id=item["id"])
    return [r["key"] for r in rows]


def release(p: Ports, *, findings: list[str] = (), item: str | None = None, actor, outside: str | None = None) -> list[str]:
    if outside is not None and item is not None:
        raise BoardError("finding release --outside takes finding keys")
    if item is not None:
        rows = p.findings.planned_for_item(p.items.get_item(item)["id"])
    else:
        rows = [p.findings.require(k) for k in findings]
        not_planned = [f"{r['key']} ({r['status']})" for r in rows if r["status"] != "planned"]
        if not_planned:
            raise BoardError(f"not planned: {', '.join(not_planned)}")
    for r in rows:
        _set_status(p, r, "open", actor)
        p.findings.clear_fixed_by(r["id"])
        if outside is not None:
            p.findings.append_outside(r["id"], outside)
    return [r["key"] for r in rows]


def resolve(p: Ports, item_key: str, actor) -> list[str]:
    rows = p.findings.planned_for_item(p.items.get_item(item_key)["id"])
    for r in rows:
        _set_status(p, r, "fixed", actor)
    return [r["key"] for r in rows]


def dismiss(p: Ports, key: str, reason: str, actor) -> None:
    row = p.findings.require(key)
    if row["status"] in ("fixed", "dismissed"):
        raise BoardError(f"{key} is already {row['status']}")
    _set_status(p, row, "dismissed", actor, reason=reason)
    if row["fixed_by_item_id"]:
        p.findings.clear_fixed_by(row["id"])
