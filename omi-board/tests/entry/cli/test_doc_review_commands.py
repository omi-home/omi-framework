"""The `doc review-*` commands through the real CLI."""
import io
from unittest import mock

import pytest
from helpers import make_root, run_cli, run_cli_json

from omi_board.entry.wiring import documents_ports
from omi_board.shared.adapters.sqlite.connection import open_board

PLAN = "docs/plans/shop.md"
SPEC = "docs/specs/shop.md"
BASE = """# Shop Implementation Plan

**Spec:** `docs/specs/shop.md`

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

**Depends:** Task 1 · **Risk:** high · **Level:** high
**Design:** `docs/design/shop/list.html`

**Interfaces:**
- `b()` in `b.py`

- [ ] **Step 1: Do b**

## Acceptance criteria

- Everything works.
"""


def line_of(needle):
    return BASE.splitlines().index(needle) + 1


def quick(line, severity="risk", text="a caller is in no Files"):
    return f"L{line}: {severity}: {text}"


@pytest.fixture
def root(tmp_path):
    root = make_root(tmp_path)
    path = root / PLAN
    path.parent.mkdir(parents=True)
    path.write_text(BASE, encoding="utf-8")
    return root


def stdin(text, fn, *args):
    with mock.patch("sys.stdin", io.StringIO(text)):
        return fn(*args)


def findings_file(root, text):
    path = root / "review.md"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_review_add_refuses_a_path_that_is_not_a_plan(root):
    (root / SPEC).parent.mkdir(parents=True)
    (root / SPEC).write_text("# Shop\n", encoding="utf-8")
    code, _, err = stdin("No findings.\n", run_cli, root, "doc", "review-add", SPEC,
                         "--version", "1", "--round", "1", "--from", "-")
    assert code == 1
    assert f"{SPEC} is not a plan: only plans are reviewed" in err
    code, _, err = run_cli(root, "doc", "review-show", SPEC)
    assert code == 1
    assert f"{SPEC} is not a plan: only plans are reviewed" in err


def test_review_add_refuses_a_version_the_board_does_not_have(root):
    code, _, err = stdin("No findings.\n", run_cli, root, "doc", "review-add", PLAN,
                         "--version", "4", "--round", "1", "--from", "-")
    assert code == 1
    assert f"{PLAN} has no version 4" in err


def test_review_answer_refuses_a_plan_that_was_never_reviewed(root):
    code, _, err = stdin("1: fixed\n", run_cli, root, "doc", "review-answer", PLAN, "--from", "-")
    assert code == 1
    assert f"{PLAN} was never reviewed" in err


def _record_three(root):
    text = "\n".join(quick(line_of("- `a()` in `a.py`"), "bug", f"finding {n}") for n in (1, 2, 3)) + "\n"
    return stdin(text, run_cli_json, root, "doc", "review-add", PLAN,
                 "--version", "1", "--round", "1", "--from", "-")


def test_review_answer_refuses_a_line_that_is_neither_form(root):
    _record_three(root)
    code, _, err = stdin("1: fixed\nmaybe\n2: fixed\n3: fixed\n", run_cli, root,
                         "doc", "review-answer", PLAN, "--from", "-")
    assert code == 1
    assert "answers line not understood: 'maybe' (use '<n>: fixed' or '<n>: rejected: <reason>')" in err
    data = run_cli_json(root, "doc", "review-show", PLAN)
    assert [f["answer"] for f in data["findings"]] == [None, None, None]


def test_review_answer_refuses_a_number_the_review_does_not_have(root):
    _record_three(root)
    code, _, err = stdin("9: fixed\n", run_cli, root, "doc", "review-answer", PLAN, "--from", "-")
    assert code == 1
    assert "the review has no finding 9" in err


def test_review_answer_refuses_a_finding_without_an_answer(root):
    _record_three(root)
    code, _, err = stdin("1: fixed\n\n", run_cli, root, "doc", "review-answer", PLAN, "--from", "-")
    assert code == 1
    assert "no answer for finding 2, 3" in err


def test_review_add_answer_and_show_with_json(root):
    text = "\n".join([
        quick(line_of("- `a()` in `a.py`"), "bug", "a caller is in no Files"),
        quick(line_of("- `b()` in `b.py`"), "nit", "tidy wording"),
        quick(line_of("- `b()` in `b.py`"), "q", "is this in scope?"),
    ]) + "\n"
    source = findings_file(root, text)
    added = run_cli_json(root, "doc", "review-add", PLAN, "--version", "1", "--round", "1", "--from", source)
    assert added["version"] == 1
    assert added["round"] == 1
    assert [(f["number"], f["severity"], f["task_number"], f["answer"]) for f in added["findings"]] == [
        (1, "bug", 1, None), (2, "q", 2, None),
    ]
    shown = run_cli_json(root, "doc", "review-show", PLAN)
    assert shown == {
        "path": PLAN, "version": 1, "next": "answer", "state": "open 2", "open": 2,
        "round": 1, "reviewed_version": 1, "findings": added["findings"],
        "changed": {"tasks": [], "new_tasks": [], "parts": []},
        "spec": SPEC, "designs": ["docs/design/shop"], "high": True,
    }
    answered = stdin("1: fixed\n2: rejected: out of scope\n", run_cli_json,
                     root, "doc", "review-answer", PLAN, "--from", "-")
    assert [f["answer"] for f in answered["findings"]] == ["fixed", "rejected: out of scope"]
    done = run_cli_json(root, "doc", "review-show", PLAN)
    assert done["next"] == "round2"
    assert done["state"] == "answered"
    assert done["open"] == 0
    assert done["findings"] == answered["findings"]
    code, out, _ = run_cli(root, "doc", "review-show", PLAN)
    assert code == 0
    assert f"1. {PLAN}:L{line_of('- `a()` in `a.py`')} [Task 1] bug: a caller is in no Files (fixed)" in out
    assert f"2. {PLAN}:L{line_of('- `b()` in `b.py`')} [Task 2] q: is this in scope? (rejected: out of scope)" in out


def test_review_add_with_no_finding_line_records_a_clean_review(root):
    source = findings_file(root, "No findings.\n")
    added = run_cli_json(root, "doc", "review-add", PLAN, "--version", "1", "--round", "1", "--from", source)
    assert added["findings"] == []
    shown = run_cli_json(root, "doc", "review-show", PLAN)
    assert shown["next"] == "none"
    assert shown["state"] == "clean"
    assert shown["round"] == 1
    assert shown["reviewed_version"] == 1
    code, out, _ = run_cli(root, "doc", "review-show", PLAN)
    assert code == 0
    assert "clean" in out


def test_review_commands_read_the_board_through_wiring(root):
    conn = open_board(root)
    try:
        assert hasattr(documents_ports(conn, root).reviews, "latest")
    finally:
        conn.close()
