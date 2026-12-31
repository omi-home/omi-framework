from ..domain.occurrences import add_occurrence, count_occurrences, occurrence_line
from ..domain.report_form import check_form
from ..domain.sanitize import MAX_REDACTIONS, REFUSAL, sanitize
from ..domain.signature import signature
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError

_OPEN = ("new", "planned")


def add_report(p: Ports, *, kind, title, body, project: str | None, blocked: bool, redact: list[str],
               allowed_roots: list[str], today: str, actor: str) -> dict:
    """File a sanitized report, or add an occurrence to the open report of the same problem. A refusal writes nothing."""
    check_form(kind, title, body)
    title, in_title = sanitize(title, redact, allowed_roots)
    body, in_body = sanitize(body, redact, allowed_roots)
    if in_title + in_body > MAX_REDACTIONS:
        raise BoardError(REFUSAL)
    line = occurrence_line(today, project, body)
    same = signature(title, body)
    match = next((r for r in p.reports.list()
                  if r["status"] in _OPEN and signature(f"{r['plugin']}: {r['title']}", r["body"]) == same), None)
    if match is None:
        plugin, _, rest = title.partition(":")
        body = add_occurrence(body, line)
        key = p.reports.add(kind, plugin.strip(), rest.strip(), body=body, blocked=blocked)
        new = True
    else:
        match = p.reports.get(match["key"])
        key, body, new = match["key"], add_occurrence(match["body"], line), False
        fields = {"body": body}
        if blocked and not match["blocked"]:
            fields["blocked"] = True
        p.reports.update(key, **fields)
    return {"key": key, "new": new, "occurrences": count_occurrences(body)}
