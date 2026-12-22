"""An agent run's outcome and the parsing of its report.md text."""
import re
from dataclasses import dataclass

STATUSES = ("DONE", "BLOCKED", "NEEDS_DECISION")


@dataclass
class Outcome:
    kind: str     # ok | blocked | needs_decision | infra | quota | stalled | no_report | cut_off (engineer only)
    detail: str


def parse_report(text: str) -> dict:
    report = {"status": None, "rulings": [], "skips": [], "outside": {}, "already_fixed": [],
              "question": ""}
    m = re.search(r"^Status:\s*(\S+)", text, re.M)
    if not m or m.group(1) not in STATUSES:
        return report
    report["status"] = m.group(1)
    report["rulings"] = [line.strip() for line in re.findall(r"^(?:Rulings:\s*)?(Ruling:.*)$", text, re.M)]
    report["skips"] = re.findall(r"Ruling:\s*skip\s+(F-\d+)", text)
    report["outside"] = dict(re.findall(r"Ruling:\s*skip\s+(F-\d+)\s+outside Files:[ \t]+(\S+)", text))
    report["already_fixed"] = re.findall(r"Ruling:\s*skip\s+(F-\d+)\s+already fixed\s*$", text, re.M)
    q = re.search(r"^Question:\s*(.*)", text, re.M | re.S)
    report["question"] = q.group(1).strip() if q else ""
    return report
