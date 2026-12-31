from dataclasses import dataclass

from omi_board.documents.domain.plan_changes import PlanChanges, changes


@dataclass(frozen=True)
class Step:
    kind: str
    state: str
    open: int = 0
    changes: PlanChanges | None = None


def next_step(review: dict | None, reviewed: str | None, approved: str | None, current: str) -> Step:
    if review is None:
        ch = changes(approved, current) if approved is not None else None
        if ch is not None and not ch:
            return Step("none", "-", 0, ch)
        return Step("review", "-", 0, ch)

    findings = review.get("findings") or []
    unanswered = sum(1 for f in findings if not f.get("answer"))
    if unanswered:
        return Step("answer", f"open {unanswered}", unanswered, None)

    ch = changes(reviewed if reviewed is not None else (approved or ""), current)
    if review.get("kind") == "skipped":
        return Step("none" if not ch else "review", "skipped", 0, ch)
    if not findings:
        return Step("none" if not ch else "review", "clean", 0, ch)
    if review.get("round") == 1:
        return Step("round2", "answered", 0, None)
    named = {f.get("task_number") for f in findings}
    remaining = PlanChanges(tuple(t for t in ch.tasks if t not in named), ch.new_tasks, ch.parts)
    return Step("none" if not remaining else "review", "answered", 0, remaining)
