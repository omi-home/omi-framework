from ..domain.quick_format import SEVERITIES
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def add_finding(p: Ports, *, item: str | None, repo: str | None, file: str, line_start: int, line_end: int | None,
                severity: str, text: str, actor) -> str:
    if severity not in SEVERITIES:
        raise BoardError(f"severity '{severity}' must be one of {'|'.join(SEVERITIES)}")
    found_in = p.items.get_item(item) if item else None
    if repo is None and found_in is not None:
        repo = found_in["repo_path"]
    number = p.findings.next_number()
    key = f"F-{number}"
    p.findings.insert_finding(number, key, found_in["id"] if found_in else None, repo, file, line_start, line_end, severity, text)
    if found_in is not None:
        p.items.log_event(found_in["id"], actor, "finding", None, f"{key} open")
    return key
