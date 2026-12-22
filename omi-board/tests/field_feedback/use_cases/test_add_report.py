import pytest
from helpers import make_root

from omi_board.entry.wiring import field_feedback_ports, items_ports
from omi_board.field_feedback.use_cases.add_report import add_report
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.list_items import list_items
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.show_item import get_item, item_dict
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
        return add_report(field_feedback_ports(conn), "OMI", kind=kind, title=title, body=body, project=project,
                          blocked=blocked, redact=[], allowed_roots=["/opt/omi"], today=today, actor="main")


def _item(conn, key):
    p = items_ports(conn)
    return item_dict(p, get_item(p, key), full=True)


def test_a_new_report_then_the_same_one_again(board):
    assert _add(board) == {"key": "OMI-1", "new": True, "occurrences": 1}
    item = _item(board, "OMI-1")
    assert (item["kind"], item["title"], item["priority"]) == ("bug", TITLE, "p2")
    assert item["labels"] == ["field-feedback", "project:minibox"]
    for section in ("## What happened", "## Expected", "## Framework", "## Reproduce"):
        assert section in item["body"]
    assert "- 2026-12-09 minibox omi-squad 0.13.0, `omi_squad.py run`" in item["body"]
    again = _add(board, title="omi-squad: the gate ignores Verify paths", project="other", today="2026-12-10")
    assert again == {"key": "OMI-1", "new": False, "occurrences": 2}
    item = _item(board, "OMI-1")
    assert item["labels"] == ["field-feedback", "project:minibox", "project:other"]
    assert "- 2026-12-10 other omi-squad" in item["body"]
    assert any(e["field"] == "body" for e in history(items_ports(board), "OMI-1"))
    assert len(list_items(items_ports(board))) == 1


def test_a_cancelled_item_is_not_a_duplicate(board):
    _add(board)
    with transaction(board):
        set_fields(items_ports(board), "OMI-1", "main", reason="not ours", status="cancelled")
    assert _add(board) == {"key": "OMI-2", "new": True, "occurrences": 1}


def test_blocked_raises_a_duplicate_to_p1(board):
    _add(board)
    assert _item(board, "OMI-1")["priority"] == "p2"
    _add(board, blocked=True)
    assert _item(board, "OMI-1")["priority"] == "p1"
    assert _add(board, kind="change", title="omi-board: other problem", blocked=True)["key"] == "OMI-2"
    assert _item(board, "OMI-2")["priority"] == "p1"


def test_no_project_leaves_no_project_label(board):
    _add(board, project=None)
    item = _item(board, "OMI-1")
    assert item["labels"] == ["field-feedback"]
    assert "- 2026-12-09 a project omi-squad" in item["body"]


@pytest.mark.parametrize("kwargs", [{"body": BODY.replace("## Expected", "## Wanted")}, {"kind": "task"},
                                    {"title": "gate ignores verify paths"},
                                    {"title": "omi-squad: a@b.io c@d.io e@f.io",
                                     "body": BODY.replace("It runs them.", "g@h.io i@j.io k@l.io")}])
def test_a_refusal_writes_nothing(board, kwargs):
    with pytest.raises(BoardError):
        _add(board, **kwargs)
    assert list_items(items_ports(board)) == []


def test_a_key_never_reaches_the_board(board):
    _add(board, title=f"omi-squad: gate leaks {KEY}", body=BODY.replace("It runs them.", f"No {KEY}."))
    _add(board, title=f"omi-squad: gate leaks {KEY}", body=BODY.replace("It runs them.", f"No {KEY}."))
    item = _item(board, "OMI-1")
    assert item["title"] == "omi-squad: gate leaks [redacted]"
    assert KEY not in item["body"] and "[redacted]" in item["body"]
    events = history(items_ports(board), "OMI-1")
    assert events and not any(KEY in str(e) for e in events)
