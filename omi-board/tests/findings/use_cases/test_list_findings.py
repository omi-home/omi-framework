import pytest
from helpers import make_root

from omi_board.entry.wiring import findings_ports, items_ports
from omi_board.findings.use_cases.add_finding import add_finding
from omi_board.findings.use_cases.list_findings import list_findings, show
from omi_board.items.use_cases.add_item import add_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    fp, ip = findings_ports(conn), items_ports(conn)
    with transaction(conn):
        add_item(ip, "OMI", "task", "Alpha", repo="sandbox/api")
        add_finding(fp, item="OMI-1", repo=None, file="api/x.go", line_start=1, line_end=None,
                    severity="nit", text="one", actor="main")
        add_finding(fp, item=None, repo="r", file="a.py", line_start=2, line_end=3,
                    severity="risk", text="two", actor="main")
    yield conn, fp
    conn.close()


def test_list_findings_filters(board):
    _, p = board
    assert [f["key"] for f in list_findings(p)] == ["F-1", "F-2"]
    assert [f["key"] for f in list_findings(p, status="open")] == ["F-1", "F-2"]
    assert [f["key"] for f in list_findings(p, repo="r")] == ["F-2"]
    assert [f["key"] for f in list_findings(p, file="api/x.go")] == ["F-1"]
    assert [f["key"] for f in list_findings(p, item="OMI-1")] == ["F-1"]
    assert list_findings(p, status="fixed") == []


def test_show_unknown_raises(board):
    _, p = board
    assert show(p, "F-2")["severity"] == "risk"
    with pytest.raises(BoardError, match="unknown finding F-9"):
        show(p, "F-9")
