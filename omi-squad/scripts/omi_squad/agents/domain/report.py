"""An agent run's outcome and the parsing of its report.md text."""
import re
from dataclasses import dataclass

STATUSES = ("DONE", "BLOCKED", "NEEDS_DECISION")


@dataclass
class Outcome:
    kind: str     # ok | blocked | needs_decision | infra | quota | stalled | no_report | cut_off (engineer only)
    detail: str


def parse_report(text: str) -> dict:
    report = {"status": None, "rulings": [], "proof": [], "skips": [], "outside": {}, "already_fixed": [],
              "question": ""}
    m = re.search(r"^Status:\s*(\S+)", text, re.M)
    if not m or m.group(1) not in STATUSES:
        return report
    report["status"] = m.group(1)
    report["rulings"] = [line.strip() for line in re.findall(r"^(?:Rulings:\s*)?(Ruling:.*)$", text, re.M)]
    proof = [line.strip() for line in re.findall(r"^Proof:(.*)$", text, re.M)]
    # A bare `none` gives no reason, so it counts as missing.
    report["proof"] = [line for line in proof if line and not re.fullmatch(r"none\W*", line, re.I)]
    report["skips"] = re.findall(r"Ruling:\s*skip\s+(F-\d+)", text)
    report["outside"] = dict(re.findall(r"Ruling:\s*skip\s+(F-\d+)\s+outside Files:[ \t]+(\S+)", text))
    report["already_fixed"] = re.findall(r"Ruling:\s*skip\s+(F-\d+)\s+already fixed\b", text, re.M)
    q = re.search(r"^Question:\s*(.*)", text, re.M | re.S)
    report["question"] = q.group(1).strip() if q else ""
    return report
