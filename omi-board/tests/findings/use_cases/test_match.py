import pytest
from helpers import make_root

from omi_board.entry.wiring import findings_ports, items_ports
from omi_board.findings.use_cases.add_finding import add_finding
from omi_board.findings.use_cases.match import match
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_files import set_files
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    fp, ip = findings_ports(conn), items_ports(conn)
    with transaction(conn):
        add_item(ip, "OMI", "task", "Beta", repo="sandbox/api")
        set_files(ip, "OMI-1", [("modify", "api/x.go")], "main")
    yield conn, fp
    conn.close()


def _add(p, file, sev, text=None):
    return add_finding(p, item=None, repo="sandbox/api", file=file, line_start=1, line_end=None,
                       severity=sev, text=text or f"{sev} in {file}", actor="main")


def test_match_only_own_files_nits_cap_and_outside_marker(board):
    _, p = board
    with transaction(conn := board[0]):
        nits = [_add(p, "api/x.go", "nit") for _ in range(4)]
        _add(p, "api/x.go", "risk")
        _add(p, "api/x.go", "bug")
        _add(p, "api/z.go", "nit")
        _add(p, "api/x.go", "nit", "nit. outside Files: x/slots.py")
        assert [f["key"] for f in match(p, "OMI-1")] == nits[:3]
