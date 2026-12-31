"""Record, answer and show the review of a plan."""
import pytest
from helpers import make_root

from omi_board.documents.use_cases.plan_review import answer, record, show
from omi_board.entry.wiring import documents_ports
from omi_board.findings.domain.quick_format import parse_quick
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError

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

### Task 3: Third

**Files:**
- Modify: `c.py`

**Depends:** Task 2 · **Risk:** medium · **Level:** medium
**Design:** `docs/design/shop/detail.html`

**Interfaces:**
- `c()` in `c.py`

- [ ] **Step 1: Do c**

## Acceptance criteria

- Everything works.
"""


def line_of(needle):
    return BASE.splitlines().index(needle) + 1


def quick(line, severity="risk", text="a caller is in no Files"):
    return f"L{line}: {severity}: {text}"


@pytest.fixture
def board(tmp_path):
    root = make_root(tmp_path)
    path = root / PLAN
    path.parent.mkdir(parents=True)
    path.write_text(BASE, encoding="utf-8")
    conn = open_board(root)
    p = documents_ports(conn, root)
    yield root, conn, p
    conn.close()


def test_show_reports_spec_designs_high_and_no_review(board):
    _, _, p = board
    data = show(p, PLAN)
    assert data == {
        "path": PLAN, "version": 1, "next": "review", "state": "-", "open": 0,
        "round": None, "reviewed_version": None, "findings": [],
        "changed": {"tasks": [], "new_tasks": [], "parts": []},
        "spec": SPEC, "designs": ["docs/design/shop"], "high": True,
    }


def test_record_for_version_one_while_version_two_exists_keeps_version_one(board):
    root, _, p = board
    show(p, PLAN)
    (root / PLAN).write_text(BASE.replace("- `c()` in `c.py`", "- `c(x)` in `c.py`"), encoding="utf-8")
    show(p, PLAN)
    findings = parse_quick("\n".join([
        quick(line_of("- `a()` in `a.py`"), "bug", "a() is called in b.py"),
        quick(line_of("## Global Constraints"), "nit", "tidy the wording"),
        quick(line_of("- `b()` in `b.py`"), "q", "is this in scope?"),
    ]), PLAN)
    review = record(p, PLAN, version=1, round=1, findings=findings)
    doc_id = p.documents.require(PLAN)["id"]
    assert review == p.reviews.latest(doc_id)
    assert review["version"] == 1
    assert review["round"] == 1
    assert [(f["number"], f["severity"], f["task_number"], f["text"]) for f in review["findings"]] == [
        (1, "bug", 1, "a() is called in b.py"),
        (2, "q", 2, "is this in scope?"),
    ]
    data = show(p, PLAN)
    assert data["version"] == 2
    assert data["reviewed_version"] == 1
    assert data["next"] == "answer"
    assert data["state"] == "open 2"
    assert data["open"] == 2
    answer(p, PLAN, "1: fixed\n2: rejected: out of scope\n")
    data = show(p, PLAN)
    assert data["next"] == "round2"
    assert data["state"] == "answered"
    assert data["changed"] == {"tasks": [3], "new_tasks": [], "parts": []}
    record(p, PLAN, version=1, round=2, findings=[])
    data = show(p, PLAN)
    assert data["reviewed_version"] == 1
    assert data["version"] == 2
    assert data["next"] == "review"
    assert data["state"] == "clean"
    assert data["changed"] == {"tasks": [3], "new_tasks": [], "parts": []}


def test_answer_with_one_bad_line_stores_nothing(board):
    _, conn, p = board
    record(p, PLAN, version=1, round=1, findings=parse_quick(
        f"{quick(line_of('- `a()` in `a.py`'), 'bug', 'one')}\n"
        f"{quick(line_of('- `b()` in `b.py`'), 'risk', 'two')}", PLAN))
    with pytest.raises(BoardError) as err:
        answer(p, PLAN, "1: fixed\nmaybe\n2: rejected: ok\n")
    assert str(err.value) == "answers line not understood: 'maybe' (use '<n>: fixed' or '<n>: rejected: <reason>')"
    assert [f["answer"] for f in p.reviews.latest(p.documents.require(PLAN)["id"])["findings"]] == [None, None]


def test_answer_errors_for_unknown_number_and_missing_answers(board):
    _, _, p = board
    record(p, PLAN, version=1, round=1, findings=parse_quick("\n".join(
        quick(line_of("- `a()` in `a.py`"), "bug", f"finding {n}") for n in (1, 2, 3)), PLAN))
    with pytest.raises(BoardError) as err:
        answer(p, PLAN, "9: fixed\n1: fixed\n2: fixed\n3: fixed\n")
    assert str(err.value) == "the review has no finding 9"
    with pytest.raises(BoardError) as err:
        answer(p, PLAN, "\n1: fixed\n\n")
    assert str(err.value) == "no answer for finding 2, 3"
    assert [f["answer"] for f in p.reviews.latest(p.documents.require(PLAN)["id"])["findings"]] == [None] * 3


def test_answer_all_or_none_then_show_round_two(board):
    _, _, p = board
    record(p, PLAN, version=1, round=1, findings=parse_quick(
        quick(line_of("- `a()` in `a.py`"), "bug", "one"), PLAN))
    got = answer(p, PLAN, "1: rejected: wrong repo\n")
    assert got["findings"][0]["answer"] == "rejected: wrong repo"
    data = show(p, PLAN)
    assert data["next"] == "round2"
    assert data["state"] == "answered"
    assert data["open"] == 0
    assert data["round"] == 1
    assert data["reviewed_version"] == 1
    assert data["spec"] == SPEC
    assert data["designs"] == ["docs/design/shop"]
    assert data["high"] is True


def test_show_before_round_two_carries_a_new_task(board):
    root, _, p = board
    record(p, PLAN, version=1, round=1, findings=parse_quick(
        quick(line_of("- `a()` in `a.py`"), "bug", "one"), PLAN))
    (root / PLAN).write_text(BASE + "\n### Task 9: Ninth\n\n**Files:**\n"
                             "- Create: `n.py`\n\n"
                             "**Depends:** Task 3 · **Risk:** low · **Level:** low\n\n"
                             "**Interfaces:**\n- `n()` in `n.py`\n\n"
                             "- [ ] **Step 1: Do n**\n", encoding="utf-8")
    answer(p, PLAN, "1: fixed\n")
    data = show(p, PLAN)
    assert data["next"] == "round2"
    assert data["state"] == "answered"
    assert data["changed"] == {"tasks": [], "new_tasks": [9], "parts": []}


def test_show_of_approved_plan_without_review(board):
    _, _, p = board
    show(p, PLAN)
    doc_id = p.documents.require(PLAN)["id"]
    p.documents.set_approved(doc_id, p.documents.latest_version(doc_id), "user")
    data = show(p, PLAN)
    assert data["next"] == "none"
    assert data["state"] == "-"
    assert data["open"] == 0
    assert data["round"] is None
    assert data["reviewed_version"] is None
    assert data["findings"] == []
    assert data["changed"] == {"tasks": [], "new_tasks": [], "parts": []}
    (board[0] / PLAN).write_text(BASE + "\n### Task 9: Ninth\n\n**Files:**\n"
                                 "- Create: `n.py`\n\n"
                                 "**Depends:** Task 3 · **Risk:** low · **Level:** low\n\n"
                                 "**Interfaces:**\n- `n()` in `n.py`\n\n"
                                 "- [ ] **Step 1: Do n**\n", encoding="utf-8")
    data = show(p, PLAN)
    assert data["version"] == 2
    assert data["next"] == "review"
    assert data["changed"] == {"tasks": [], "new_tasks": [9], "parts": []}


def test_show_spec_line_without_backticks_or_absent(board):
    root, _, p = board
    (root / PLAN).write_text(BASE.replace("**Spec:** `docs/specs/shop.md`\n\n", ""), encoding="utf-8")
    assert show(p, PLAN)["spec"] is None
    (root / PLAN).write_text(BASE.replace("**Spec:** `docs/specs/shop.md`", "**Spec:** docs/specs/a.md"),
                             encoding="utf-8")
    assert show(p, PLAN)["spec"] == "docs/specs/a.md"


def test_answer_refuses_a_number_answered_twice(board):
    _, _, p = board
    record(p, PLAN, version=1, round=1, findings=parse_quick("\n".join(
        quick(line_of("- `a()` in `a.py`"), "bug", f"finding {n}") for n in (1, 2)), PLAN))
    with pytest.raises(BoardError) as err:
        answer(p, PLAN, "1: fixed\n1: rejected: no\n2: fixed\n")
    assert str(err.value) == "finding 1 is answered twice"
    assert [f["answer"] for f in p.reviews.latest(p.documents.require(PLAN)["id"])["findings"]] == [None, None]
