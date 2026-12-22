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
    conn, p = board
    with transaction(conn):
        nits = [_add(p, "api/x.go", "nit") for _ in range(4)]
        _add(p, "api/x.go", "risk")
        _add(p, "api/x.go", "bug")
        _add(p, "api/z.go", "nit")
        _add(p, "api/x.go", "nit", "nit. outside Files: x/slots.py")
        assert [f["key"] for f in match(p, "OMI-1")] == nits[:3]


def _board_files(conn, p, paths):
    with transaction(conn):
        set_files(items_ports(conn), "OMI-1", [("modify", x) for x in paths], "main")


def test_match_skips_nit_naming_a_file_outside_files(board):
    conn, p = board
    _board_files(conn, p, ["a/x.py"])
    with transaction(conn):
        _add(p, "a/x.py", "nit", "fix by editing a/y.py")
        assert match(p, "OMI-1") == []


def test_match_keeps_nit_naming_its_own_file(board):
    conn, p = board
    _board_files(conn, p, ["a/x.py"])
    with transaction(conn):
        k = _add(p, "a/x.py", "nit", "rename in a/x.py")
        assert [f["key"] for f in match(p, "OMI-1")] == [k]


def test_match_keeps_nit_naming_a_file_in_files(board):
    conn, p = board
    _board_files(conn, p, ["a/x.py", "a/y.py"])
    with transaction(conn):
        k = _add(p, "a/x.py", "nit", "also touch a/y.py")
        assert [f["key"] for f in match(p, "OMI-1")] == [k]


def test_match_limit_counts_after_skip(board):
    conn, p = board
    _board_files(conn, p, ["a/x.py"])
    with transaction(conn):
        _add(p, "a/x.py", "nit", "edit a/other.py")
        rest = [_add(p, "a/x.py", "nit") for _ in range(3)]
        assert [f["key"] for f in match(p, "OMI-1", 3)] == rest
