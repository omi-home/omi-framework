from ..domain.occurrences import add_occurrence, count_occurrences
from ..domain.report_form import sections
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError

STATUSES = ("new", "planned", "done", "dismissed", "open")
_CLOSED = ("done", "dismissed")


def _seen(r: dict) -> dict:
    return {**r, "seen": count_occurrences(r["body"])}


def _require_open(r: dict) -> None:
    if r["status"] in _CLOSED:
        raise BoardError(f"{r['key']} is already {r['status']}")


def _occurrence_lines(body: str) -> list[str]:
    span = next(((start, end) for heading, start, end in reversed(sections(body))
                 if heading.lower() == "occurrences"), None)
    return [] if span is None else [line for line in body[span[0]:span[1]].splitlines() if line.startswith("- ")]


def list_reports(p: Ports, *, status=None, plugin=None) -> list[dict]:
    if status is not None and status not in STATUSES:
        raise BoardError(f"status '{status}' must be new|planned|done|dismissed|open")
    rows = p.reports.list()
    if status == "open":
        rows = [r for r in rows if r["status"] in ("new", "planned")]
    elif status is not None:
        rows = [r for r in rows if r["status"] == status]
    if plugin is not None:
        rows = [r for r in rows if r["plugin"] == plugin]
    return [_seen(r) for r in rows]


def show(p: Ports, key: str) -> dict:
    return _seen(p.reports.get(key))


def plan(p: Ports, key: str, item_key: str) -> str:
    _require_open(p.reports.get(key))
    if moved := p.reports.moved_key(item_key):
        raise BoardError(f"{item_key} is now {moved}")
    if p.reports.item_status(item_key) == "cancelled":
        raise BoardError(f"{item_key} is cancelled")
    p.reports.add_fix(key, item_key, "hand")
    return p.reports.get(key)["status"]


def dismiss(p: Ports, key: str, reason: str) -> None:
    if not reason.strip():
        raise BoardError("dismiss needs a reason")
    _require_open(p.reports.get(key))
    p.reports.update(key, status="dismissed", reason=reason.strip())


def same(p: Ports, key: str, other_key: str) -> None:
    if key == other_key:
        raise BoardError(f"{key} cannot be the same as itself")
    first = p.reports.get(key)
    _require_open(first)
    second = p.reports.get(other_key)
    _require_open(second)
    body = second["body"]
    for line in _occurrence_lines(first["body"]):
        body = add_occurrence(body, line)
    fields = {"body": body}
    if first["blocked"] and not second["blocked"]:
        fields["blocked"] = True
    p.reports.add_fixes_of(key, other_key)
    p.reports.update(other_key, **fields)
    p.reports.update(key, status="dismissed", reason=f"same as {other_key}", same_as=other_key)
