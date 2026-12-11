"""An agent run's outcome and the parsing of its report.md."""
import re
from dataclasses import dataclass
from pathlib import Path

STATUSES = ("DONE", "BLOCKED", "NEEDS_DECISION")


@dataclass
class Outcome:
    kind: str     # ok | blocked | needs_decision | infra | quota | stalled | no_report (engineer only)
    detail: str


def read_report(path: Path) -> dict:
    report = {"status": None, "rulings": [], "skips": [], "question": ""}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return report
    m = re.search(r"^Status:\s*(\S+)", text, re.M)
    if not m or m.group(1) not in STATUSES:
        return report
    report["status"] = m.group(1)
    report["rulings"] = [line.strip() for line in re.findall(r"^(?:Rulings:\s*)?(Ruling:.*)$", text, re.M)]
    report["skips"] = re.findall(r"Ruling:\s*skip\s+(F-\d+)", text)
    q = re.search(r"^Question:\s*(.*)", text, re.M | re.S)
    report["question"] = q.group(1).strip() if q else ""
    return report
