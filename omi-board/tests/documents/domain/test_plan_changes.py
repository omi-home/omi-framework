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


def test_task_at_line_under_acceptance_criteria_is_none():
    line = BASE.splitlines().index("- Everything works.") + 1
    assert task_at(BASE, line) is None


def test_task_at_line_under_notes_heading_is_none():
    text = BASE.replace("## Acceptance criteria", "### Notes\n\n- a note\n\n## Acceptance criteria")
    line = text.splitlines().index("- a note") + 1
    assert task_at(text, line) is None


def test_criterion_changed_under_subheading_of_acceptance_criteria():
    text = BASE.replace("- Everything works.", "### Web\n\n- Everything works.")
    new = text.replace("- Everything works.", "- Everything works in a browser.")
    assert changes(text, new) == PlanChanges((), (), ("Acceptance criteria",))


def test_constraint_changed_under_subheading_of_global_constraints():
    text = BASE.replace("- stdlib only.", "### Names\n\n- stdlib only.")
    new = text.replace("- stdlib only.", "- Python stdlib only.")
    assert changes(text, new) == PlanChanges((), (), ("Global Constraints",))


def test_step_changed_when_task_1_follows_global_constraints_directly():
    text = BASE.replace("## Review Focus\n\n- Check Task 2.\n\n---\n\n", "")
    new = text.replace("**Step 1: Write a**", "**Step 1: Write a and b**")
    assert not changes(text, new)


def test_constraint_after_fenced_heading_inside_global_constraints():
    text = BASE.replace("- stdlib only.", "```\n## x\n```\n- stdlib only.")
    new = text.replace("- stdlib only.", "- stdlib only, no deps.")
    assert changes(text, new) == PlanChanges((), (), ("Global Constraints",))


def test_interfaces_after_fenced_task_heading_in_task_3():
    text = _edit_task(
        BASE, 3,
        "**Interfaces:**\n- `c()` in `c.py`",
        "**Interfaces:**\n```\n### Task 9: fake\n```\n- `c()` in `c.py`",
    )
    new = text.replace("- `c()` in `c.py`", "- `c(x)` in `c.py`")
    assert changes(text, new) == PlanChanges((3,), (), ())


UNREADABLE = _edit_task(BASE, 3, "- Modify: `c.py`", "- Changed: a.py")


def test_equal_unreadable_texts_are_empty_without_parsing():
    assert changes(UNREADABLE, UNREADABLE) == PlanChanges()
    assert not changes(UNREADABLE, UNREADABLE)


SPLIT = """
### Task 3.1: Third A

**Files:**
- Modify: `c.py`

**Interfaces:**
- `c()` in `c.py`

- [ ] **Step 1: Do c**

### Task 3.2: Third B

**Files:**
- Test: `test_c.py`

**Depends:** Task 3.1

**Interfaces:**
- `test_c.py`

- [ ] **Step 1: Test c**
"""


def test_splitting_a_task():
    start = BASE.index("### Task 3:")
    end = BASE.index("## Acceptance criteria")
    group = ("### Task 3: Third\n\n**Interfaces:**\n- `c()` in `c.py`\n\n"
             "- [ ] **Step 1: Do c**\n\n")
    new = BASE[:start] + group + SPLIT.lstrip("\n") + "\n" + BASE[end:]
    assert changes(BASE, new) == PlanChanges((3,), ("3.1", "3.2"), ())


def test_task_at_a_sub_task():
    text = ("# Plan\n\n### Task 3: Third\n\n### Task 3.1: First part\n\n"
            "**Depends:** Task 3\n\n### Task 3.10: Tenth part\n")
    heading = text.splitlines().index("### Task 3.1: First part") + 1
    assert task_at(text, heading) == "3.1"
    assert task_at(text, heading + 2) == "3.1"
    tenth = text.splitlines().index("### Task 3.10: Tenth part") + 1
    assert task_at(text, tenth) == "3.10"
    malformed = text + "### Task 5.1.2: Too deep\n"
    assert task_at(malformed, len(malformed.splitlines())) is None
