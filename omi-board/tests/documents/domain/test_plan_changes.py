import pytest

from omi_board.documents.domain.plan_changes import PlanChanges, changes, task_at

BASE = """# Shop Implementation Plan

**Goal:** Sell things online.

**Spec:** `docs/specs/shop.md`

## Global Constraints

- stdlib only.

## Review Focus

- Check Task 2.

---

### Task 1: First

**Files:**
- Create: `a.py`
- Test: `test_a.py`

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
- Test: `test_c.py`

**Depends:** Task 2 · **Risk:** medium · **Level:** medium

**Interfaces:**
- `c()` in `c.py`

- [ ] **Step 1: Do c**

## Acceptance criteria

- Everything works.
"""

TASK9 = """
### Task 9: Ninth

**Files:**
- Create: `n.py`

**Depends:** Task 3 · **Risk:** low · **Level:** low

**Interfaces:**
- `n()` in `n.py`

- [ ] **Step 1: Do n**
"""


def _edit_task(text, number, old, new):
    start = text.index(f"### Task {number}:")
    end = text.find("\n## ", start)
    if end < 0:
        end = len(text)
    section = text[start:end]
    assert old in section
    return text[:start] + section.replace(old, new, 1) + text[end:]


def _drop_part(text, name):
    start = text.index(f"## {name}")
    end = text.find("\n## ", start + 1)
    if end < 0:
        end = len(text)
    return text[:start] + text[end:]


def test_empty_when_text_is_the_same():
    assert not changes(BASE, BASE)
    assert changes(BASE, BASE) == PlanChanges((), (), ())


def test_path_added_to_files_of_task_3_is_empty():
    new = _edit_task(BASE, 3, "- Test: `test_c.py`\n", "- Test: `test_c.py`\n- Modify: `extra.py`\n")
    assert not changes(BASE, new)


def test_path_removed_from_files_of_task_3_needs_review():
    new = _edit_task(BASE, 3, "- Test: `test_c.py`\n", "")
    assert changes(BASE, new) == PlanChanges((3,), (), ())


def test_step_text_ticked_and_metadata_changes_are_empty():
    step_text = _edit_task(BASE, 3, "**Step 1: Do c**", "**Step 1: Do c carefully**")
    step_ticked = _edit_task(BASE, 3, "- [ ] **Step 1: Do c**", "- [x] **Step 1: Do c**")
    meta = _edit_task(BASE, 3,
                      "**Depends:** Task 2 · **Risk:** medium · **Level:** medium",
                      "**Depends:** Task 1 · **Risk:** low · **Level:** low")
    for new in (step_text, step_ticked, meta):
        assert not changes(BASE, new)


def test_interfaces_of_task_3_changed():
    new = _edit_task(BASE, 3, "- `c()` in `c.py`", "- `c(x)` in `c.py`")
    assert changes(BASE, new) == PlanChanges((3,), (), ())


def test_task_9_added():
    new = BASE.replace("## Acceptance criteria", TASK9.lstrip("\n") + "\n## Acceptance criteria")
    assert changes(BASE, new) == PlanChanges((), (9,), ())


def test_task_3_removed():
    start = BASE.index("### Task 3:")
    end = BASE.index("## Acceptance criteria")
    new = BASE[:start] + BASE[end:]
    assert changes(BASE, new) == PlanChanges((3,), (), ())


def test_global_constraints_changed_added_or_removed():
    changed = BASE.replace("- stdlib only.", "- stdlib only, no deps.")
    assert changes(BASE, changed) == PlanChanges((), (), ("Global Constraints",))
    without = _drop_part(BASE, "Global Constraints")
    assert changes(without, BASE) == PlanChanges((), (), ("Global Constraints",))
    assert changes(BASE, without) == PlanChanges((), (), ("Global Constraints",))


def test_acceptance_criteria_changed_added_or_removed():
    changed = BASE.replace("- Everything works.", "- Everything works on Linux.")
    assert changes(BASE, changed) == PlanChanges((), (), ("Acceptance criteria",))
    without = _drop_part(BASE, "Acceptance criteria")
    assert changes(without, BASE) == PlanChanges((), (), ("Acceptance criteria",))
    assert changes(BASE, without) == PlanChanges((), (), ("Acceptance criteria",))


def test_goal_and_review_focus_changes_are_empty():
    goal = BASE.replace("**Goal:** Sell things online.", "**Goal:** Sell more things online.")
    focus = BASE.replace("- Check Task 2.", "- Check Task 3.")
    assert not changes(BASE, goal)
    assert not changes(BASE, focus)


def test_plan_changes_bool_is_false_only_when_all_three_are_empty():
    assert not PlanChanges((), (), ())
    assert bool(PlanChanges((3,), (), ()))
    assert bool(PlanChanges((), (9,), ()))
    assert bool(PlanChanges((), (), ("Global Constraints",)))


def test_task_at_line_in_task_2():
    heading = BASE.splitlines().index("### Task 2: Second") + 1
    assert task_at(BASE, heading) == 2
    assert task_at(BASE, heading + 4) == 2


def test_task_at_line_in_header_is_none():
    assert task_at(BASE, 1) is None
    goal = BASE.splitlines().index("**Goal:** Sell things online.") + 1
    assert task_at(BASE, goal) is None
    assert task_at(BASE, 0) is None
    assert task_at(BASE, 1000) is None


def test_task_at_ignores_heading_inside_code_fence():
    text = _edit_task(
        BASE, 2,
        "- [ ] **Step 1: Do b**",
        "```\n### Task 9: fake\n```\nafter the fence\n\n- [ ] **Step 1: Do b**",
    )
    fake = text.splitlines().index("### Task 9: fake") + 1
    assert task_at(text, fake) == 2
    assert task_at(text, fake + 2) == 2
