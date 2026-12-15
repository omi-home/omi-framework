import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.findings.adapters.sqlite_findings import SqliteFindings
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_files import set_files
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    ip = items_ports(conn)
    with transaction(conn):
        add_item(ip, "OMI", "task", "Alpha", repo="sandbox/api")
        set_files(ip, "OMI-1", [("modify", "api/x.go")], "main")
    yield conn
    conn.close()


def test_sqlite_findings_round_trip(board):
    repo = SqliteFindings(board)
    ip = items_ports(board)
    with transaction(board):
        item_id = ip.items.get_item("OMI-1")["id"]
        assert repo.next_number() == 1
        repo.insert_finding(1, "F-1", item_id, "sandbox/api", "api/x.go", 1, None, "nit", "one")
        assert repo.next_number() == 2
        row = repo.require("F-1")
        assert repo.item_key(item_id) == "OMI-1"
        assert repo.item_key(None) is None
        d = repo.finding_dict(row)
        assert (d["key"], d["status"], d["severity"], d["repo"], d["found_in"]) == ("F-1", "open", "nit", "sandbox/api", "OMI-1")
        assert [r["key"] for r in repo.filtered(None, None, None, None)] == ["F-1"]
        assert [r["key"] for r in repo.filtered("open", None, None, item_id)] == ["F-1"]
        assert [r["key"] for r in repo.matched(item_id, "sandbox/api", 3)] == ["F-1"]
        assert repo.planned_for_item(item_id) == []
        repo.set_status(row["id"], "planned", fixed_by_item_id=item_id)
        assert [r["key"] for r in repo.planned_for_item(item_id)] == ["F-1"]
        repo.clear_fixed_by(row["id"])
        assert repo.require("F-1")["fixed_by_item_id"] is None
        with pytest.raises(BoardError, match="unknown finding"):
            repo.require("F-9")
