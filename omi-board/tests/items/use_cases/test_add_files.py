"""items.use_cases.add_files: scope-added files are marked origin='scope' and log one history event."""
import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_files import add_files
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_files import set_files
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_add_files_marks_scope_origin_and_logs_reason(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "T")
        set_files(p, "OMI-1", [("modify", "omi-board/scripts/omi_board/items.py")], "main")
        added = add_files(p, "OMI-1", ["omi-board/tests/test_items.py", "omi-board/README.md",
                                      "omi-board/scripts/omi_board/items.py"], "outside Files, auto-added: test or doc", "squad")
        assert added == ["omi-board/tests/test_items.py", "omi-board/README.md"]
        rows = conn.execute("SELECT action, path, origin FROM item_files WHERE item_id=1 ORDER BY id").fetchall()
        assert [tuple(r) for r in rows] == [
            ("modify", "omi-board/scripts/omi_board/items.py", "plan"),
            ("modify", "omi-board/tests/test_items.py", "scope"),
            ("modify", "omi-board/README.md", "scope"),
        ]
        events = [tuple(r) for r in conn.execute(
            "SELECT actor, field, old_value, new_value FROM item_events WHERE item_id=1 ORDER BY id").fetchall()]
        # exactly one files event for the add, carrying the reason
        files_events = [e for e in events if e[1] == "files"]
        assert len(files_events) == 2  # set_files + add_files
        assert files_events[1][0] == "squad"
        assert "omi-board/tests/test_items.py" in (files_events[1][3] or "")
        assert "outside Files, auto-added: test or doc" in (files_events[1][3] or "")

        # adding nothing (all already listed) adds nothing and logs nothing
        again = add_files(p, "OMI-1", ["omi-board/tests/test_items.py"], "again", "squad")
        assert again == []
        files_events2 = conn.execute("SELECT count(*) FROM item_events WHERE item_id=1 AND field='files'").fetchone()[0]
        assert files_events2 == 2

        # a path given twice in one call is added once (no UNIQUE violation)
        dup = add_files(p, "OMI-1", ["omi-board/docs/x.md", "omi-board/docs/x.md"], "dup", "squad")
        assert dup == ["omi-board/docs/x.md"]
