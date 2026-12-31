import re

from ...plans.domain.plan_parser import parse_plan
from ...shared.domain.errors import BoardError
from ..domain.doc_paths import norm
from ..domain.plan_changes import PlanChanges, task_at
from ..domain.review_state import next_step
from ..ports import Ports

_ANSWER = re.compile(r"^(\d+): (fixed|rejected: .+)$")
_BACKTICK = re.compile(r"`([^`]+)`")


def _plan_row(p: Ports, rel: str):
    rel = norm(rel)
    p.syncer.sync([rel])
    row = p.documents.require(rel)
    if row["kind"] != "plan":
        raise BoardError(f"{row['path']} is not a plan: only plans are reviewed")
    return row


def record(p: Ports, rel: str, *, version: int, round: int, findings: list[dict]) -> dict:
    """Record a review for the version of the plan the reviewer read, not for the latest one."""
    row = _plan_row(p, rel)
    text = p.documents.version_content(row["id"], version)
    if text is None:
        raise BoardError(f"{row['path']} has no version {version}")
    kept = [{"severity": f["severity"], "line_start": f["line_start"],
             "task_number": task_at(text, f["line_start"]), "text": f["text"]}
            for f in findings if f["severity"] != "nit"]
    p.reviews.add(row["id"], p.documents.version_id(row["id"], version), round, "reviewed", None, kept)
    return p.reviews.latest(row["id"])


def answer(p: Ports, rel: str, text: str) -> dict:
    """Validate every answer line before writing any of them."""
    row = _plan_row(p, rel)
    review = p.reviews.latest(row["id"])
    if review is None:
        raise BoardError(f"{row['path']} was never reviewed")
    numbers = {f["number"] for f in review["findings"]}
    given = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _ANSWER.match(line)
        if not m:
            raise BoardError(f"answers line not understood: '{line}' (use '<n>: fixed' or '<n>: rejected: <reason>')")
        number = int(m.group(1))
        if number not in numbers:
            raise BoardError(f"the review has no finding {number}")
        if number in given:
            raise BoardError(f"finding {number} is answered twice")
        given[number] = m.group(2)
    missing = [n for n in sorted(numbers) if n not in given]
    if missing:
        raise BoardError("no answer for finding " + ", ".join(str(n) for n in missing))
    for number, value in given.items():
        p.reviews.answer(review["id"], number, value)
    return p.reviews.latest(row["id"])


def show(p: Ports, rel: str) -> dict:
    row = _plan_row(p, rel)
    doc = p.documents.doc_dict(row)
    current = p.documents.version_content(row["id"], doc["latest"])
    approved = (p.documents.version_content(row["id"], doc["approved_number"])
                if doc["approved_number"] is not None else None)
    review = p.reviews.latest(row["id"])
    reviewed = (p.documents.version_content(row["id"], review["version"])
                if review is not None else None)
    step = next_step(review, reviewed, approved, current)
    plan = parse_plan(current, row["path"])
    spec = plan["spec"]
    if spec:
        m = _BACKTICK.search(spec)
        spec = m.group(1) if m else spec
    designs = list(dict.fromkeys("/".join(t["design"].split("/")[:3]) for t in plan["tasks"] if t["design"]))
    changed = step.changes or PlanChanges()
    return {
        "path": row["path"], "version": doc["latest"],
        "next": step.kind, "state": step.state, "open": step.open,
        "round": review["round"] if review else None,
        "reviewed_version": review["version"] if review else None,
        "findings": review["findings"] if review else [],
        "changed": {"tasks": list(changed.tasks), "new_tasks": list(changed.new_tasks), "parts": list(changed.parts)},
        "spec": spec, "designs": designs,
        "high": any(t["risk"] == "high" for t in plan["tasks"]),
    }
