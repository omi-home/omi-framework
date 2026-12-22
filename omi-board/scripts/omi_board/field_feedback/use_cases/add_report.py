from ..domain.occurrences import add_occurrence, count_occurrences, occurrence_line
from ..domain.report_form import check_form
from ..domain.sanitize import MAX_REDACTIONS, REFUSAL, sanitize
from ..domain.signature import signature
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError

LABEL = "field-feedback"
_CLOSED = ("done", "cancelled")
_LOWER_THAN_P1 = ("p2", "p3")


def add_report(p: Ports, prefix: str, *, kind, title, body, project: str | None, blocked: bool, redact: list[str],
               allowed_roots: list[str], today: str, actor: str) -> dict:
    """File a sanitized report, or add an occurrence to the open report of the same problem. A refusal writes nothing."""
    check_form(kind, title, body)
    title, in_title = sanitize(title, redact, allowed_roots)
    body, in_body = sanitize(body, redact, allowed_roots)
    if in_title + in_body > MAX_REDACTIONS:
        raise BoardError(REFUSAL)
    line = occurrence_line(today, project, body)
    labels = [LABEL] + ([f"project:{project}"] if project else [])
    same = signature(title, body)
    match = next((item for item in p.items.list_items(LABEL)
                  if item["status"] not in _CLOSED and signature(item["title"], item["body"]) == same), None)
    if match is None:
        body = add_occurrence(body, line)
        key = p.items.add_item(prefix, kind, title, body=body, priority="p1" if blocked else "p2", actor=actor)
        new = True
    else:
        key, body, new = match["key"], add_occurrence(match["body"], line), False
        fields = {"body": body}
        if blocked and match["priority"] in _LOWER_THAN_P1:
            fields["priority"] = "p1"
        p.items.set_fields(key, actor, **fields)
    for label in labels:
        p.items.add_label(key, label, actor)
    return {"key": key, "new": new, "occurrences": count_occurrences(body)}
