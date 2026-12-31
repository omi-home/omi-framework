from omi_board.documents.domain.plan_changes import PlanChanges
from omi_board.documents.domain.review_state import Step, next_step

BASE = """# Shop Implementation Plan

**Goal:** Sell things online.

## Global Constraints

- stdlib only.

### Task 1: First

**Files:**
- Create: `a.py`

**Depends:** none · **Risk:** low · **Level:** low

**Interfaces:**
- `a()` in `a.py`

- [ ] **Step 1: Write a**

### Task 2: Second

**Files:**
- Modify: `b.py`

**Depends:** Task 1 · **Risk:** medium · **Level:** medium

**Interfaces:**
- `b()` in `b.py`

- [ ] **Step 1: Do b**

### Task 3: Third

**Files:**
- Modify: `c.py`

**Depends:** Task 2 · **Risk:** medium · **Level:** medium

**Interfaces:**
- `c()` in `c.py`

- [ ] **Step 1: Do c**

## Acceptance criteria

- Everything works.
"""


def _edit_task(text, number, old, new):
    start = text.index(f"### Task {number}:")
    end = text.find("\n## ", start)
    if end < 0:
        end = len(text)
    section = text[start:end]
    assert old in section
    return text[:start] + section.replace(old, new, 1) + text[end:]


def _interfaces_changed(text, number):
    sigs = {1: "- `a()` in `a.py`", 2: "- `b()` in `b.py`", 3: "- `c()` in `c.py`"}
    return _edit_task(text, number, sigs[number], sigs[number].replace("()", "(x)"))


def _finding(number, task_number, answer=None):
    return {"number": number, "severity": "risk", "line_start": 10, "task_number": task_number,
            "text": f"finding {number}", "answer": answer}


def _review(round=1, kind="reviewed", findings=()):
    return {"id": 1, "round": round, "kind": kind, "reason": None, "version": 1, "findings": list(findings)}


def test_no_review_and_approved_text_unchanged():
    assert next_step(None, None, BASE, BASE) == Step("none", "-", 0, PlanChanges())


def test_no_review_and_approved_text_changed():
    current = _interfaces_changed(BASE, 3)
    assert next_step(None, None, BASE, current) == Step("review", "-", 0, PlanChanges((3,), (), ()))
    assert next_step(None, None, None, current) == Step("review", "-", 0, None)


def test_finding_without_answer_wins():
    review = _review(findings=[_finding(1, 2, "fixed"), _finding(2, 3, None), _finding(3, 3, "")])
    assert next_step(review, BASE, None, BASE) == Step("answer", "open 2", 2, None)


def test_round_one_with_all_findings_answered_waits_for_round_two():
    review = _review(round=1, findings=[_finding(1, 3, "fixed")])
    assert next_step(review, BASE, None, BASE) == Step("round2", "answered", 0, PlanChanges())


def test_skipped_review_with_no_changes_then_changes():
    review = _review(kind="skipped")
    assert next_step(review, BASE, None, BASE) == Step("none", "skipped", 0, PlanChanges())
    current = _interfaces_changed(BASE, 3)
    assert next_step(review, BASE, None, current) == Step("review", "skipped", 0, PlanChanges((3,), (), ()))


def test_clean_review_with_no_changes_then_changes():
    review = _review()
    assert next_step(review, BASE, None, BASE) == Step("none", "clean", 0, PlanChanges())
    current = _interfaces_changed(BASE, 3)
    assert next_step(review, BASE, None, current) == Step("review", "clean", 0, PlanChanges((3,), (), ()))


def test_round_two_answered_with_only_named_tasks_changed():
    review = _review(round=2, findings=[_finding(1, 2, "fixed"), _finding(2, 3, "rejected: ok")])
    current = _interfaces_changed(_interfaces_changed(BASE, 2), 3)
    assert next_step(review, BASE, None, current) == Step("none", "answered", 0, PlanChanges())


def test_round_two_answered_with_unnamed_task_or_new_task_or_part_changed():
    review = _review(round=2, findings=[_finding(1, 2, "fixed")])
    named_changed = _interfaces_changed(BASE, 2)
    unnamed = _interfaces_changed(named_changed, 3)
    assert next_step(review, BASE, None, unnamed) == Step("review", "answered", 0, PlanChanges((3,), (), ()))
    new_task = BASE.replace("## Acceptance criteria",
                            "### Task 9: Ninth\n\n**Interfaces:**\n- `n()`\n\n## Acceptance criteria")
    assert next_step(review, BASE, None, new_task) == Step("review", "answered", 0,
                                                           PlanChanges((), (9,), ()))
    part = BASE.replace("- stdlib only.", "- stdlib only and nothing else.")
    assert next_step(review, BASE, None, part) == Step("review", "answered", 0,
                                                       PlanChanges((), (), ("Global Constraints",)))


def test_review_compares_reviewed_version_not_approved_version():
    review = _review()
    approved = _interfaces_changed(BASE, 2)
    assert next_step(review, BASE, approved, approved) == Step("review", "clean", 0, PlanChanges((2,), (), ()))


def test_round_one_carries_changes_no_finding_names():
    review = _review(round=1, findings=[_finding(1, 2, "fixed")])
    assert next_step(review, BASE, None, _interfaces_changed(BASE, 2)) == Step("round2", "answered", 0, PlanChanges())
    assert next_step(review, BASE, None, _interfaces_changed(BASE, 3)) == Step(
        "round2", "answered", 0, PlanChanges((3,), (), ()))
    new_task = BASE.replace("## Acceptance criteria",
                            "### Task 9: Ninth\n\n**Interfaces:**\n- `n()`\n\n## Acceptance criteria")
    assert next_step(review, BASE, None, new_task) == Step("round2", "answered", 0,
                                                           PlanChanges((), (9,), ()))
    part = BASE.replace("- stdlib only.", "- stdlib only and nothing else.")
    assert next_step(review, BASE, None, part) == Step("round2", "answered", 0,
                                                       PlanChanges((), (), ("Global Constraints",)))


UNREADABLE = _edit_task(BASE, 3, "- Modify: `c.py`", "- Changed: a.py")


def test_unreadable_compared_text_asks_for_review_in_every_state():
    cases = [
        (None, "-"),
        (_review(kind="skipped"), "skipped"),
        (_review(), "clean"),
        (_review(round=1, findings=[_finding(1, 3, "fixed")]), "answered"),
        (_review(round=2, findings=[_finding(1, 3, "fixed")]), "answered"),
    ]
    for review, state in cases:
        want = Step("review", state, 0, None)
        assert next_step(review, UNREADABLE, None, BASE) == want
        assert next_step(review, BASE, None, UNREADABLE) == want
    assert next_step(None, None, UNREADABLE, BASE) == Step("review", "-", 0, None)
    assert next_step(None, None, BASE, UNREADABLE) == Step("review", "-", 0, None)


def test_unreadable_equal_texts_are_not_parsed():
    assert next_step(None, None, UNREADABLE, UNREADABLE) == Step("none", "-", 0, PlanChanges())
    assert next_step(_review(kind="skipped"), UNREADABLE, None, UNREADABLE) == Step(
        "none", "skipped", 0, PlanChanges())
    assert next_step(_review(), UNREADABLE, None, UNREADABLE) == Step("none", "clean", 0, PlanChanges())
    assert next_step(_review(round=1, findings=[_finding(1, 3, "fixed")]), UNREADABLE, None, UNREADABLE) == Step(
        "round2", "answered", 0, PlanChanges())
    assert next_step(_review(round=2, findings=[_finding(1, 3, "fixed")]), UNREADABLE, None, UNREADABLE) == Step(
        "none", "answered", 0, PlanChanges())


def test_unanswered_finding_does_not_compare_unreadable_texts():
    review = _review(findings=[_finding(1, 3, None)])
    assert next_step(review, UNREADABLE, None, UNREADABLE) == Step("answer", "open 1", 1, None)
    assert next_step(review, BASE, None, UNREADABLE) == Step("answer", "open 1", 1, None)
