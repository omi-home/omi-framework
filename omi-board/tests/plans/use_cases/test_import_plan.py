"""plans.use_cases.import_plan: a plan becomes a feature item and one task item per section, idempotently."""
import shutil
from pathlib import Path

import pytest
from helpers import workspace

from omi_board.coordination.use_cases.locks import lock
from omi_board.entry.wiring import (coordination_ports, field_feedback_ports, items_ports, milestones_ports,
                                    plans_ports)
from omi_board.field_feedback.use_cases.handle_report import same
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.show_item import get_item, item_dict
from omi_board.plans.use_cases.import_plan import import_plan
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "plan.md"


@pytest.fixture
def board(tmp_path):
    root = workspace(tmp_path, "sandbox/api")
    plan = root / "docs/plans/shop.md"
    plan.parent.mkdir(parents=True)
    shutil.copy(FIXTURE, plan)
    conn = open_board(root)
    yield conn, root, plan
    conn.close()


def _import(conn, root, plan, repo=None):
    with transaction(conn):
        return import_plan(plans_ports(conn, root), plan, repo=repo, actor="main")


def test_import_plan_creates_feature_and_tasks_with_the_workspace_repo(board):
    conn, root, plan = board
    out = _import(conn, root, plan)
    assert (out["feature"], out["created"], out["updated"], out["missing"]) == (
        "OMI-1", ["OMI-1", "OMI-2", "OMI-3", "OMI-4"], [], [])
    assert out["repo"] == "sandbox/api" and [t["number"] for t in out["tasks"]] == [1, 2, 3]
    assert out["documents"]["added"] == ["docs/plans/shop.md"]
    task = get_item(items_ports(conn), "OMI-3")
    assert (task["plan_path"], task["plan_task_number"], task["repo_path"]) == ("docs/plans/shop.md", 2, "sandbox/api")


def test_import_plan_again_changes_nothing(board):
    conn, root, plan = board
    _import(conn, root, plan)
    again = _import(conn, root, plan)
    assert (again["created"], again["updated"], again["missing"]) == ([], [], [])
    assert (again["documents"]["added"], again["documents"]["versioned"]) == ([], [])


def test_import_plan_reports_a_task_the_plan_dropped(board):
    conn, root, plan = board
    _import(conn, root, plan)
    text = plan.read_text(encoding="utf-8")
    plan.write_text(text[:text.index("### Task 3:")], encoding="utf-8")
    assert _import(conn, root, plan)["missing"] == [3]


def test_import_plan_refuses_a_plan_without_tasks_and_an_unreadable_plan(board):
    conn, root, plan = board
    plan.write_text("# Empty Plan\n", encoding="utf-8")
    with pytest.raises(BoardError, match="no '### Task <n>: <title>' sections"):
        _import(conn, root, plan)
    with pytest.raises(BoardError, match="cannot read plan"):
        _import(conn, root, root / "nope.md")


def _move_stage(board, key, stage):
    conn, _, _ = board
    with transaction(conn):
        set_fields(items_ports(conn), key, "main", stage=stage)


def _stage(board, key):
    conn, _, _ = board
    return get_item(items_ports(conn), key)["stage"]


def _plan_with_tasks(root, plan, numbers):
    sections = {
        1: "### Task 1: First\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n- Create: `a.py`\n",
        2: "### Task 2: Second\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n- Create: `b.py`\n",
    }
    plan.write_text("# Shop Implementation Plan\n\n**Goal:** Sell things online.\n\n" + "".join(sections[n] for n in numbers), encoding="utf-8")


def test_new_task_of_started_plan_is_not_ready(board):
    conn, root, plan = board
    _plan_with_tasks(root, plan, [1])
    first = _import(conn, root, plan)
    _move_stage(board, first["created"][1], "done")
    _plan_with_tasks(root, plan, [1, 2])
    out = _import(conn, root, plan)
    new_key = out["created"][0]
    assert get_item(items_ports(conn), new_key)["status"] == "todo"
    assert _stage(board, new_key) is None


def test_new_task_of_unstarted_plan_has_no_stage(board):
    conn, root, plan = board
    _plan_with_tasks(root, plan, [1])
    _import(conn, root, plan)
    _plan_with_tasks(root, plan, [1, 2])
    out = _import(conn, root, plan)
    new_key = out["created"][0]
    assert _stage(board, new_key) is None


def test_reimport_never_changes_an_existing_stage(board):
    conn, root, plan = board
    _plan_with_tasks(root, plan, [1])
    first = _import(conn, root, plan)
    _move_stage(board, first["created"][1], "done")
    _move_stage(board, first["feature"], "ready")
    _plan_with_tasks(root, plan, [1, 2])
    out = _import(conn, root, plan)
    new_key = out["created"][0]
    assert new_key not in out["updated"]
    assert _stage(board, first["feature"]) == "ready"
    assert _stage(board, first["created"][1]) == "done"
    # Re-import again: the task just created (no stage yet) must stay without a stage, not be listed ready.
    again = _import(conn, root, plan)
    assert _stage(board, new_key) is None


def test_reimport_keeps_scope_files_of_an_open_task(board):
    conn, root, plan = board
    _plan_with_tasks(root, plan, [1])
    out = _import(conn, root, plan)
    key = out["created"][1]
    _move_stage(board, key, "running")
    with transaction(conn):
        from omi_board.items.use_cases.add_files import add_files
        add_files(items_ports(conn), key, ["extra-tests/test_a.py"], "outside Files, auto-added: test or doc", "squad")
    _plan_with_tasks(root, plan, [1, 2])
    _import(conn, root, plan)
    from omi_board.items.use_cases.show_item import item_dict
    item = item_dict(items_ports(conn), get_item(items_ports(conn), key))
    paths = [f["path"] for f in item["files"]]
    assert "extra-tests/test_a.py" in paths
    # and the plan's own file is still there
    assert "a.py" in paths


def test_reimport_drops_scope_files_of_a_done_task(board):
    conn, root, plan = board
    _plan_with_tasks(root, plan, [1])
    out = _import(conn, root, plan)
    key = out["created"][1]
    _move_stage(board, key, "done")
    with transaction(conn):
        from omi_board.items.use_cases.add_files import add_files
        add_files(items_ports(conn), key, ["extra-tests/test_a.py"], "outside Files, auto-added: test or doc", "squad")
    _plan_with_tasks(root, plan, [1])
    _import(conn, root, plan)
    from omi_board.items.use_cases.show_item import item_dict
    item = item_dict(items_ports(conn), get_item(items_ports(conn), key))
    paths = [f["path"] for f in item["files"]]
    assert "extra-tests/test_a.py" not in paths
    assert "a.py" in paths


def test_import_plan_outside_docs_records_no_documents(board):
    conn, root, plan = board
    out = _import(conn, root, FIXTURE, repo="r")
    assert out["documents"] == {"added": [], "versioned": [], "missing": []}
    assert get_item(items_ports(conn), "OMI-1")["repo_path"] == "r"


def _add_report(conn, status=None):
    reports = field_feedback_ports(conn).reports
    with transaction(conn):
        key = reports.add("bug", "omi-board", "gate fails", "body", False)
        if status == "dismissed":
            reports.update(key, status="dismissed", reason="not a bug")
    return key


def _report(conn, key):
    return field_feedback_ports(conn).reports.get(key)


def _plan_with_fixes(root, plan, fixes_by_task):
    sections = []
    for number, fixes in fixes_by_task.items():
        fixes_line = f"**Fixes:** {', '.join(fixes)}\n" if fixes else ""
        sections.append(f"### Task {number}: Task {number}\n\n{fixes_line}**Depends:** none · **Risk:** low\n\n"
                        f"**Files:**\n- Create: `f{number}.py`\n")
    plan.write_text("# Shop Implementation Plan\n\n**Goal:** Sell things online.\n\n" + "".join(sections),
                    encoding="utf-8")


def _nothing_written(conn):
    return conn.execute("SELECT count(*) FROM items").fetchone()[0] == 0


def test_import_plan_refuses_a_word_that_is_not_a_feedback_key(board):
    conn, root, plan = board
    _plan_with_fixes(root, plan, {1: ["OMI-9"]})
    with pytest.raises(BoardError, match="Task 1: Fixes: 'OMI-9' is not a feedback key"):
        _import(conn, root, plan)
    assert _nothing_written(conn)


def test_import_plan_refuses_an_unknown_feedback_key(board):
    conn, root, plan = board
    _plan_with_fixes(root, plan, {1: ["FB-9"]})
    with pytest.raises(BoardError, match="Task 1: Fixes: unknown feedback FB-9"):
        _import(conn, root, plan)
    assert _nothing_written(conn)


def test_import_plan_refuses_a_dismissed_feedback_key(board):
    conn, root, plan = board
    key = _add_report(conn, status="dismissed")
    _plan_with_fixes(root, plan, {1: [key]})
    with pytest.raises(BoardError, match=f"Task 1: Fixes: {key} is dismissed"):
        _import(conn, root, plan)
    assert _nothing_written(conn)


def test_import_plan_refuses_a_dismissed_report_and_names_the_one_it_is_same_as(board):
    conn, root, plan = board
    first = _add_report(conn)
    second = _add_report(conn)
    p = field_feedback_ports(conn)
    with transaction(conn):
        same(p, first, second)
    _plan_with_fixes(root, plan, {1: [first]})
    with pytest.raises(BoardError,
                       match=f"Task 1: Fixes: {first} is dismissed: same as {second}, write {second} instead"):
        _import(conn, root, plan)
    assert _nothing_written(conn)


def test_import_plan_sets_a_planned_report_and_accepts_it_when_done(board):
    conn, root, plan = board
    key = _add_report(conn)
    _plan_with_fixes(root, plan, {1: [key]})
    out = _import(conn, root, plan)
    assert (_report(conn, key)["status"], _report(conn, key)["fixes"]) == ("planned", [out["created"][1]])
    _move_stage(board, out["created"][1], "done")
    assert _report(conn, key)["status"] == "done"
    again = _import(conn, root, plan)
    assert (again["created"], again["updated"]) == ([], [])
    assert _report(conn, key)["status"] == "done"


def test_import_plan_taking_a_key_out_of_the_plan_makes_the_report_new(board):
    conn, root, plan = board
    key = _add_report(conn)
    _plan_with_fixes(root, plan, {1: [key]})
    out = _import(conn, root, plan)
    _plan_with_fixes(root, plan, {1: []})
    again = _import(conn, root, plan)
    assert out["created"][1] in again["updated"]
    assert (_report(conn, key)["status"], _report(conn, key)["fixes"]) == ("new", [])


def test_import_plan_keeps_a_hand_fix(board):
    conn, root, plan = board
    key = _add_report(conn)
    other = _add_report(conn)
    _plan_with_fixes(root, plan, {1: [key]})
    out = _import(conn, root, plan)
    task_key, feature_key = out["created"][1], out["feature"]
    reports = field_feedback_ports(conn).reports
    with transaction(conn):
        reports.add_fix(key, feature_key, "hand")
        reports.add_fix(other, task_key, "hand")
    _plan_with_fixes(root, plan, {1: []})
    _import(conn, root, plan)
    assert _report(conn, key)["status"] == "planned"
    assert (_report(conn, key)["fixes"], _report(conn, other)["fixes"]) == ([feature_key], [task_key])
    origins = dict(conn.execute("SELECT r.key, f.origin FROM feedback_fixes f JOIN feedback_reports r"
                                " ON r.id=f.report_id JOIN items i ON i.id=f.item_id WHERE i.key=?", (task_key,))
                   .fetchall())
    assert origins == {other: "hand"}


def test_two_tasks_of_a_plan_fix_one_report_only_when_both_are_done(board):
    conn, root, plan = board
    key = _add_report(conn)
    _plan_with_fixes(root, plan, {1: [key], 2: [key]})
    out = _import(conn, root, plan)
    assert (_report(conn, key)["status"], _report(conn, key)["fixes"]) == (
        "planned", [out["created"][1], out["created"][2]])
    _move_stage(board, out["created"][1], "done")
    assert _report(conn, key)["status"] == "planned"
    _move_stage(board, out["created"][2], "done")
    assert _report(conn, key)["status"] == "done"


def test_cancelling_both_tasks_of_a_report_makes_it_new(board):
    conn, root, plan = board
    key = _add_report(conn)
    _plan_with_fixes(root, plan, {1: [key], 2: [key]})
    out = _import(conn, root, plan)
    for task_key in out["created"][1:]:
        with transaction(conn):
            set_fields(items_ports(conn), task_key, "main", status="cancelled", reason="dropped")
    assert _report(conn, key)["status"] == "new"
    assert set(_report(conn, key)["fixes"]) == set(out["created"][1:])


def _plan_of_two(plan, first, second):
    """A plan of two tasks, each (its Files bullets, its step)."""
    plan.write_text("# Shop Implementation Plan\n\n**Goal:** Sell things online.\n\n" + "".join(
        f"### Task {n}: Task {n}\n\n**Files:**\n{files}\n\n**Depends:** none · **Risk:** low\n\n"
        f"- [ ] **Step 1:** {step}\n\n" for n, (files, step) in enumerate((first, second), start=1)), encoding="utf-8")


USES_A, USES_B = "- Test: `t.py` (uses a.py)", "- Test: `t.py` (uses b.py)"


@pytest.mark.parametrize("first, second, depends, locks_both", [
    pytest.param((USES_A, "Go."), (USES_B, "Go."), False, True, id="both-run"),
    pytest.param((USES_A, "Extend `t.py`."), (USES_B, "Go."), False, True, id="first-edits"),
    pytest.param((USES_A, "Go."), ("- Modify: `t.py`", "Go."), False, True, id="second-edits"),
    pytest.param((USES_A, "Extend `t.py`."), (USES_B, "Extend `t.py`."), True, False, id="both-name-it-in-a-step"),
    pytest.param(("- Test: `t.py`", "Go."), ("- Test: `t.py`", "Go."), True, False, id="plain-tests"),
    pytest.param(("- Modify: `a.py`", "Go."), ("- Modify: `a.py`", "Go."), True, False, id="both-modify"),
    pytest.param(("- Create: `t.py`", "Go."), (USES_B, "Go."), True, True, id="first-creates"),
    pytest.param(("- Modify: `t.py`\n" + USES_A, "Go."), ("- Modify: `t.py`", "Go."), True, False, id="modify-and-uses"),
])
def test_only_a_file_both_tasks_edit_makes_a_dependency_and_a_lock_conflict(board, first, second, depends, locks_both):
    conn, root, plan = board
    _plan_of_two(plan, first, second)
    _, one, two = _import(conn, root, plan)["created"]
    p, cp = items_ports(conn), coordination_ports(conn)
    assert item_dict(p, get_item(p, two))["depends_on"] == ([one] if depends else [])
    with transaction(conn):
        lock(cp, one, "main")
        if locks_both:
            lock(cp, two, "main")
        else:
            with pytest.raises(BoardError, match=rf"locked: [at]\.py \({one}\)"):
                lock(cp, two, "main")


def test_a_reimport_marks_run_only_files(board):
    conn, root, plan = board
    other = ("- Create: `c.py`", "Go.")
    _plan_of_two(plan, ("- Modify: `a.py`\n- Test: `t.py`", "Go."), other)
    key = _import(conn, root, plan)["created"][1]
    _plan_of_two(plan, ("- Modify: `a.py`\n" + USES_A, "Go."), other)
    assert _import(conn, root, plan)["updated"] == [key]
    p = items_ports(conn)
    assert item_dict(p, get_item(p, key))["files"] == [
        {"action": "modify", "path": "a.py"}, {"action": "test", "path": "t.py", "run_only": True}]
    assert _import(conn, root, plan)["updated"] == []


def _section(number, title, depends="none", files=(), extra=""):
    return (number, title, depends, list(files), extra)


def _sub_task_plan(sections):
    lines = ["# Shop Implementation Plan", "", "**Spec:** `docs/specs/shop.md`", "",
             "**Goal:** Sell things online.", ""]
    for number, title, depends, files, extra in sections:
        lines += [f"### Task {number}: {title}", "", f"**Depends:** {depends} · **Risk:** low"]
        if extra:
            lines.append(extra)
        lines += ["", "**Files:**"]
        lines += [f"- {action}: `{path}`" for action, path in files]
        lines.append("")
    return "\n".join(lines)


def _import_sections(conn, root, plan, sections, repo=None):
    plan.write_text(_sub_task_plan(sections), encoding="utf-8")
    return _import(conn, root, plan, repo=repo)


GROUP = _section(5, "Five", files=[("Modify", "g.py")])
ONE = _section("5.1", "Five one", files=[("Create", "a.py")],
               extra="**Design:** `docs/design/one/list.html`")
TWO = _section("5.2", "Five two", files=[("Create", "b.py")])
SIX = _section(6, "Six", depends="Task 5", files=[("Create", "c.py")])
BASE = [GROUP, ONE, TWO, SIX]


def _sub_task_board(tmp_path, name):
    root = workspace(tmp_path / name, "sandbox/api")
    (root / "docs/specs").mkdir(parents=True)
    (root / "docs/specs/shop.md").write_text("# Shop\n", encoding="utf-8")
    (root / "docs/design/one").mkdir(parents=True)
    (root / "docs/design/one/list.html").write_text("<p>x</p>", encoding="utf-8")
    plan = root / "docs/plans/shop.md"
    plan.parent.mkdir(parents=True)
    conn = open_board(root)
    return conn, root, plan


def _keys(conn):
    return {r["plan_task_number"]: r["key"]
            for r in plans_ports(conn).plans.plan_tasks("docs/plans/shop.md")}


def _state(conn):
    return tuple(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                 for table in ("items", "item_dependencies", "item_files", "item_links", "item_events"))


def test_sub_tasks(tmp_path, subtests):
    with subtests.test("Task 5, 5.1, 5.2 and Task 6 with Depends: Task 5"):
        conn, root, plan = _sub_task_board(tmp_path, "group")
        try:
            p = items_ports(conn)
            out = _import_sections(conn, root, plan, [GROUP, TWO, ONE, SIX])
            assert out["created"] == ["OMI-1", "OMI-2", "OMI-3", "OMI-4", "OMI-5"]
            by = _keys(conn)
            assert (by[5], by["5.1"], by["5.2"], by[6]) == tuple(out["created"][1:])
            group, one, two, six = by[5], by["5.1"], by["5.2"], by[6]
            assert item_dict(p, get_item(p, one))["parent"] == group
            assert item_dict(p, get_item(p, two))["parent"] == group
            assert item_dict(p, get_item(p, group))["parent"] == out["feature"]
            assert item_dict(p, get_item(p, six))["parent"] == out["feature"]
            assert item_dict(p, get_item(p, group))["sub_tasks"] == [one, two]
            assert item_dict(p, get_item(p, group))["files"] == []
            assert item_dict(p, get_item(p, one))["kind"] == "task"
            assert [f["path"] for f in item_dict(p, get_item(p, one))["files"]] == ["a.py"]
            assert get_item(p, one)["repo_path"] == "sandbox/api"
            assert {"kind": "plan", "target": "docs/plans/shop.md"} in item_dict(p, get_item(p, one))["links"]
            assert {"kind": "spec", "target": "docs/specs/shop.md"} in item_dict(p, get_item(p, one))["links"]
            assert {"kind": "design", "target": "docs/design/one/list.html"} in item_dict(p, get_item(p, one))["links"]
            assert "ui" in item_dict(p, get_item(p, one))["labels"]
            assert item_dict(p, get_item(p, six))["depends_on"] == [group]
            assert item_dict(p, get_item(p, one))["depends_on"] == []
            assert item_dict(p, get_item(p, two))["depends_on"] == []
        finally:
            conn.close()

    with subtests.test("Task 6 depends on the group and on a sub-task's file, then drops both"):
        conn, root, plan = _sub_task_board(tmp_path, "both-deps")
        try:
            p = items_ports(conn)
            _import_sections(conn, root, plan, [GROUP, ONE, TWO, _section(
                6, "Six", depends="Task 5", files=[("Modify", "a.py"), ("Create", "c.py")])])
            by = _keys(conn)
            six = by[6]
            assert item_dict(p, get_item(p, six))["depends_on"] == [by[5], by["5.1"]]
            again = _import_sections(conn, root, plan, [GROUP, ONE, TWO, _section(
                6, "Six", depends="none", files=[("Create", "c.py")])])
            assert six in again["updated"]
            assert item_dict(p, get_item(p, six))["depends_on"] == []
        finally:
            conn.close()

    with subtests.test("two sub-tasks edit one file"):
        conn, root, plan = _sub_task_board(tmp_path, "shared-file")
        try:
            p = items_ports(conn)
            _import_sections(conn, root, plan, [GROUP,
                _section("5.1", "Five one", files=[("Modify", "shared.py")]),
                _section("5.2", "Five two", files=[("Modify", "shared.py")])])
            by = _keys(conn)
            assert item_dict(p, get_item(p, by["5.2"]))["depends_on"] == [by["5.1"]]
        finally:
            conn.close()

    with subtests.test("a sub-task depending on its group is refused"):
        conn, root, plan = _sub_task_board(tmp_path, "cycle")
        try:
            with pytest.raises(BoardError, match="dependency cycle:"):
                _import_sections(conn, root, plan, [GROUP, _section("5.1", "Five one", depends="Task 5")])
            assert _nothing_written(conn)
        finally:
            conn.close()

    with subtests.test("ready group gets a sub-task"):
        conn, root, plan = _sub_task_board(tmp_path, "ready")
        try:
            board = (conn, root, plan)
            p = items_ports(conn)
            out = _import_sections(conn, root, plan, [GROUP])
            group = out["created"][1]
            _move_stage(board, group, "ready")
            assert [f["path"] for f in item_dict(p, get_item(p, group))["files"]] == ["g.py"]
            out = _import_sections(conn, root, plan, [GROUP, ONE])
            assert len(out["created"]) == 1
            one = out["created"][0]
            assert item_dict(p, get_item(p, group))["files"] == []
            assert get_item(p, group)["stage"] is None
            assert item_dict(p, get_item(p, group))["sub_tasks"] == [one]
        finally:
            conn.close()

    with subtests.test("quota-stopped group with agent runs gets a sub-task"):
        conn, root, plan = _sub_task_board(tmp_path, "quota")
        try:
            board = (conn, root, plan)
            p = items_ports(conn)
            out = _import_sections(conn, root, plan, [GROUP])
            group = out["created"][1]
            _move_stage(board, group, "ready")
            conn.execute("INSERT INTO agent_runs(item_id, slot) VALUES (?, 'eng-1')", (get_item(p, group)["id"],))
            before = _state(conn)
            with pytest.raises(BoardError, match=f"{group} has started work and waits to run again"):
                _import_sections(conn, root, plan, [GROUP, ONE])
            assert _state(conn) == before
            assert get_item(p, group)["stage"] == "ready"
            assert [f["path"] for f in item_dict(p, get_item(p, group))["files"]] == ["g.py"]
        finally:
            conn.close()

    with subtests.test("group at stage gate gets a sub-task"):
        conn, root, plan = _sub_task_board(tmp_path, "gate")
        try:
            board = (conn, root, plan)
            p = items_ports(conn)
            out = _import_sections(conn, root, plan, [GROUP])
            group = out["created"][1]
            _move_stage(board, group, "gate")
            before = _state(conn)
            with pytest.raises(BoardError, match=rf"{group} is running \(stage gate\): wait for its stop line"):
                _import_sections(conn, root, plan, [GROUP, ONE])
            assert _state(conn) == before
            assert get_item(p, group)["stage"] == "gate"
            assert item_dict(p, get_item(p, group))["sub_tasks"] == []
        finally:
            conn.close()

    with subtests.test("group at stage waiting gets a sub-task and keeps its locks"):
        conn, root, plan = _sub_task_board(tmp_path, "waiting")
        try:
            board = (conn, root, plan)
            p, cp = items_ports(conn), coordination_ports(conn)
            out = _import_sections(conn, root, plan, [GROUP])
            group = out["created"][1]
            _move_stage(board, group, "waiting")
            with transaction(conn):
                lock(cp, group, "main")
            out = _import_sections(conn, root, plan, [GROUP, ONE])
            row = get_item(p, group)
            assert (row["stage"], row["status"]) == ("waiting", "todo")
            assert item_dict(p, get_item(p, group))["sub_tasks"] == out["created"]
            locked = [r[0] for r in conn.execute("SELECT path FROM file_locks WHERE item_id=?", (row["id"],))]
            assert locked == ["g.py"]
        finally:
            conn.close()

    with subtests.test("a new sub-task takes the repo its group has now"):
        conn, root, plan = _sub_task_board(tmp_path, "group-repo")
        try:
            p = items_ports(conn)
            _import_sections(conn, root, plan, [GROUP])
            group = _keys(conn)[5]
            with transaction(conn):
                set_fields(p, group, "main", repo="sandbox/web")
            _import_sections(conn, root, plan, [GROUP, ONE])
            assert get_item(p, _keys(conn)["5.1"])["repo_path"] == "sandbox/web"
        finally:
            conn.close()

    with subtests.test("an import with --repo sets the group and its new sub-task"):
        conn, root, plan = _sub_task_board(tmp_path, "group-repo-explicit")
        try:
            p = items_ports(conn)
            _import_sections(conn, root, plan, [GROUP])
            group = _keys(conn)[5]
            with transaction(conn):
                set_fields(p, group, "main", repo="sandbox/web")
            _import_sections(conn, root, plan, [GROUP, ONE], repo="sandbox/api")
            by = _keys(conn)
            assert get_item(p, by[5])["repo_path"] == "sandbox/api"
            assert get_item(p, by["5.1"])["repo_path"] == "sandbox/api"
        finally:
            conn.close()

    with subtests.test("the same plan imported twice"):
        conn, root, plan = _sub_task_board(tmp_path, "twice")
        try:
            p = items_ports(conn)
            out = _import_sections(conn, root, plan, BASE)
            again = _import_sections(conn, root, plan, BASE)
            assert (again["created"], again["updated"], again["missing"]) == ([], [], [])
            assert get_item(p, _keys(conn)["5.1"])["kind"] == "task"
            assert _import_sections(conn, root, plan, [GROUP, ONE])["missing"] == ["5.2", 6]
        finally:
            conn.close()

    with subtests.test("a sub-task gets the title another sub-task had"):
        conn, root, plan = _sub_task_board(tmp_path, "renumbered")
        try:
            p = items_ports(conn)
            _import_sections(conn, root, plan, BASE)
            by = _keys(conn)
            title = get_item(p, by["5.2"])["title"]
            sections = [GROUP, _section("5.1", title, files=ONE[3], extra=ONE[4]), TWO, SIX]
            message = rf"Task 5\.1 '{title}' has the title of {by['5.2']} \(Task 5\.2\),.*renumbered"
            with pytest.raises(BoardError, match=message):
                _import_sections(conn, root, plan, sections)
            assert get_item(p, by["5.1"])["title"] == "Five one"
        finally:
            conn.close()

    with subtests.test("a sub-task keeps its Fixes and milestone, a group its own"):
        conn, root, plan = _sub_task_board(tmp_path, "fixes")
        try:
            p = items_ports(conn)
            key, group_fix = _add_report(conn), _add_report(conn)
            with transaction(conn):
                from omi_board.milestones.use_cases.add_milestone import add_milestone
                add_milestone(milestones_ports(conn), "M1", None)
            sections = [_section(4, "Four", files=[("Create", "d.py")]),
                        _section(5, "Five", depends="Task 4", files=GROUP[3],
                                 extra=f"**Fixes:** {group_fix}"),
                        _section("5.1", "Five one", files=ONE[3], extra=f"**Fixes:** {key}"),
                        TWO, SIX]
            text = _sub_task_plan(sections).replace("**Goal:**", "**Milestone:** M1\n\n**Goal:**")
            plan.write_text(text, encoding="utf-8")
            out = _import(conn, root, plan)
            by = _keys(conn)
            assert _report(conn, key)["fixes"] == [by["5.1"]]
            assert _report(conn, group_fix)["fixes"] == [by[5]]
            assert item_dict(p, get_item(p, by[5]))["depends_on"] == [by[4]]
            assert item_dict(p, get_item(p, by["5.1"]))["depends_on"] == []
            assert get_item(p, by["5.1"])["milestone_id"] is not None
            assert get_item(p, by[5])["milestone_id"] is not None
            assert _import(conn, root, plan)["updated"] == []
        finally:
            conn.close()
