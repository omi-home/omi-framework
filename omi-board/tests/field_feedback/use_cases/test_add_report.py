import pytest
from helpers import make_root

from omi_board.entry.wiring import field_feedback_ports, items_ports
from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
from omi_board.field_feedback.domain.occurrences import count_occurrences
from omi_board.field_feedback.use_cases.add_report import add_report
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.list_items import list_items
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

TITLE = "omi-squad: gate ignores verify paths"
BODY = ("## What happened\n\nThe gate ignored the verify paths.\n\n## Expected\n\nIt runs them.\n\n"
        "## Framework\n\nomi-squad 0.13.0, `omi_squad.py run`\n\n## Reproduce\n\n1. Run a task.\n")
KEY = "sk-ABCdef1234567890ABCdef1234567890"


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn
    conn.close()


def _add(conn, title=TITLE, body=BODY, kind="bug", project="minibox", blocked=False, today="2026-12-09"):
    with transaction(conn):
        return add_report(field_feedback_ports(conn), kind=kind, title=title, body=body, project=project,
                          blocked=blocked, redact=[], allowed_roots=["/opt/omi"], today=today, actor="main")


def _report(conn, key):
    return SqliteReports(conn).get(key)


def test_a_new_report_then_the_same_one_again(board):
    assert _add(board) == {"key": "FB-1", "new": True, "occurrences": 1}
    r = _report(board, "FB-1")
    assert (r["kind"], r["plugin"], r["title"], r["status"], r["blocked"]) == (
        "bug", "omi-squad", "gate ignores verify paths", "new", False)
    for section in ("## What happened", "## Expected", "## Framework", "## Reproduce"):
        assert section in r["body"]
    assert "- 2026-12-09 minibox omi-squad 0.13.0, `omi_squad.py run`" in r["body"]
    again = _add(board, title="omi-squad: the gate ignores Verify paths", project="other", today="2026-12-10")
    assert again == {"key": "FB-1", "new": False, "occurrences": 2}
    assert "- 2026-12-10 other omi-squad" in _report(board, "FB-1")["body"]
    assert len(SqliteReports(board).list()) == 1
    assert list_items(items_ports(board)) == []
    assert board.execute("SELECT count(*) FROM item_labels").fetchone()[0] == 0


def test_a_done_report_is_not_a_duplicate(board):
    _add(board)
    with transaction(board):
        field_feedback_ports(board).reports.update("FB-1", status="done")
    assert _add(board) == {"key": "FB-2", "new": True, "occurrences": 1}


def test_a_dismissed_report_is_not_a_duplicate(board):
    _add(board)
    with transaction(board):
        field_feedback_ports(board).reports.update("FB-1", status="dismissed", reason="not ours")
    assert _add(board) == {"key": "FB-2", "new": True, "occurrences": 1}


def test_a_planned_report_takes_an_occurrence_and_a_done_one_files_new(board):
    _add(board)
    ip = items_ports(board)
    with transaction(board):
        item_key = add_item(ip, "OMI", "task", "Fix the gate", body="", risk=None, level=None, repo=None,
                            parent=None, actor="main")
        report_id = board.execute("SELECT id FROM feedback_reports WHERE key='FB-1'").fetchone()[0]
        item_id = ip.items.get_item(item_key)["id"]
        board.execute("INSERT INTO feedback_fixes(report_id, item_id, origin) VALUES (?,?, 'plan')",
                      (report_id, item_id))
    assert SqliteReports(board).get("FB-1")["status"] == "planned"
    assert _add(board, today="2026-12-10") == {"key": "FB-1", "new": False, "occurrences": 2}
    with transaction(board):
        set_fields(ip, item_key, "main", status="done")
    assert SqliteReports(board).get("FB-1")["status"] == "done"
    assert _add(board, today="2026-12-11") == {"key": "FB-2", "new": True, "occurrences": 1}


def test_blocked_stays_true_on_a_second_sighting(board):
    _add(board)
    assert _report(board, "FB-1")["blocked"] is False
    assert _add(board, blocked=True) == {"key": "FB-1", "new": False, "occurrences": 2}
    assert _report(board, "FB-1")["blocked"] is True
    assert _add(board, kind="change", title="omi-board: other problem", blocked=True) == {
        "key": "FB-2", "new": True, "occurrences": 1}
    assert _report(board, "FB-2")["blocked"] is True


def test_an_idea_needs_only_one_line_of_text(board):
    assert _add(board, kind="idea", title="omi-board: a feedback page", body="One line of text.\n") == {
        "key": "FB-1", "new": True, "occurrences": 1}
    r = _report(board, "FB-1")
    assert (r["kind"], r["plugin"], r["title"], r["status"]) == ("idea", "omi-board", "a feedback page", "new")
    assert r["body"].endswith("- 2026-12-09 minibox\n")
    with pytest.raises(BoardError, match="field-feedback: the body is empty"):
        _add(board, kind="idea", title="omi-board: a feedback page", body="  \n")
    assert len(SqliteReports(board).list()) == 1


def test_no_project_still_names_a_project_in_the_occurrence_line(board):
    _add(board, project=None)
    assert "- 2026-12-09 a project omi-squad" in _report(board, "FB-1")["body"]


@pytest.mark.parametrize("kwargs", [{"body": BODY.replace("## Expected", "## Wanted")}, {"kind": "task"},
                                    {"title": "gate ignores verify paths"},
                                    {"title": "omi-squad: a@b.io c@d.io e@f.io",
                                     "body": BODY.replace("It runs them.", "g@h.io i@j.io k@l.io")}])
def test_a_refusal_writes_nothing(board, kwargs):
    with pytest.raises(BoardError):
        _add(board, **kwargs)
    assert SqliteReports(board).list() == []


def test_a_key_never_reaches_the_board(board):
    _add(board, title=f"omi-squad: gate leaks {KEY}", body=BODY.replace("It runs them.", f"No {KEY}."))
    _add(board, title=f"omi-squad: gate leaks {KEY}", body=BODY.replace("It runs them.", f"No {KEY}."))
    r = _report(board, "FB-1")
    assert (r["plugin"], r["title"]) == ("omi-squad", "gate leaks [redacted]")
    assert KEY not in r["body"] and "[redacted]" in r["body"]
    assert count_occurrences(r["body"]) == 2
