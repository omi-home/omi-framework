import pytest
from helpers import make_root

from omi_board.entry.wiring import findings_ports, items_ports
from omi_board.findings.use_cases.add_finding import add_finding
from omi_board.items.use_cases.add_item import add_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    fp, ip = findings_ports(conn), items_ports(conn)
    with transaction(conn):
        add_item(ip, "OMI", "task", "Alpha", repo="sandbox/api")
    yield conn, fp
    conn.close()


def test_add_finding_inherits_repo_from_item(board):
    conn, p = board
    with transaction(conn):
        key = add_finding(p, item="OMI-1", repo=None, file="api/x.go", line_start=1, line_end=None,
                          severity="nit", text="nit in api/x.go", actor="main")
        key2 = add_finding(p, item=None, repo="r", file="a.py", line_start=2, line_end=3,
                           severity="risk", text="risky", actor="main")
    assert (key, key2) == ("F-1", "F-2")
    with transaction(conn):
        pass
    from omi_board.findings.use_cases.list_findings import show
    assert show(p, "F-1")["repo"] == "sandbox/api"
    assert show(p, "F-1")["found_in"] == "OMI-1"
    assert show(p, "F-2")["repo"] == "r"


def test_add_finding_rejects_bad_severity(board):
    _, p = board
    with pytest.raises(BoardError, match="must be one of"):
        add_finding(p, item=None, repo=None, file="a.py", line_start=1, line_end=None,
                    severity="oops", text="x", actor="main")
