import pytest
from helpers import make_root

from omi_board.entry.wiring import findings_ports, items_ports
from omi_board.findings.use_cases.add_finding import add_finding
from omi_board.findings.use_cases.lifecycle import dismiss, plan, release, resolve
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
        add_item(ip, "OMI", "task", "Beta", repo="sandbox/api")
        add_finding(fp, item="OMI-1", repo=None, file="api/x.go", line_start=1, line_end=None,
                    severity="nit", text="one", actor="main")
        add_finding(fp, item="OMI-1", repo=None, file="api/x.go", line_start=1, line_end=None,
                    severity="risk", text="two", actor="main")
    yield conn, fp
    conn.close()


def test_lifecycle_plan_release_resolve_dismiss(board):
    conn, p = board
    with transaction(conn):
        assert plan(p, ["F-1", "F-2"], "OMI-2", "main") == ["F-1", "F-2"]
        with pytest.raises(BoardError, match="not open"):
            plan(p, ["F-1"], "OMI-2", "main")
        assert release(p, findings=["F-2"], actor="main") == ["F-2"]
        assert resolve(p, "OMI-2", "main") == ["F-1"]
        f1 = show(p, "F-1")
        assert (f1["status"], f1["fixed_by"]) == ("fixed", "OMI-2")
        assert show(p, "F-2")["status"] == "open"
        dismiss(p, "F-2", "by design", "main")
        assert show(p, "F-2")["reason"] == "by design"
        assert list_findings(p, status="open") == []
        with pytest.raises(BoardError, match="already fixed"):
            dismiss(p, "F-1", "x", "main")


def test_release_with_outside_marks_open_and_skips_match(board):
    # Catches: release --outside reopening a finding without the `outside Files:` marker, so
    # `finding match` attaches it again to a task that does not list the path it needs.
    from omi_board.findings.use_cases.match import match

    conn, p = board
    with transaction(conn):
        # F-1's file api/x.go is not in OMI-1's Files yet: make OMI-1 list it so match can see it.
        from omi_board.items.use_cases.set_files import set_files

        set_files(items_ports(conn), "OMI-1", [("modify", "api/x.go")], "main")
        plan(p, ["F-1"], "OMI-2", "main")
        assert [f["key"] for f in match(p, "OMI-1")] == []
        assert release(p, findings=["F-1"], actor="main", outside="omi-squad/x.py") == ["F-1"]
        f1 = show(p, "F-1")
        assert f1["status"] == "open"
        assert f1["text"].endswith(" outside Files: omi-squad/x.py"), f1["text"]
        # A second release with `outside` must not add the marker twice.
        plan(p, ["F-1"], "OMI-2", "main")
        release(p, findings=["F-1"], actor="main", outside="omi-squad/x.py")
        text = show(p, "F-1")["text"]
        assert text.count("outside Files:") == 1, text
        assert [f["key"] for f in match(p, "OMI-1")] == []
        with pytest.raises(BoardError, match=r"finding release --outside takes finding keys"):
            release(p, findings=[], item="OMI-2", actor="main", outside="omi-squad/x.py")


def test_release_by_item_and_not_planned(board):
    conn, p = board
    with transaction(conn):
        with pytest.raises(BoardError, match="not planned"):
            release(p, findings=["F-1"], actor="main")
        plan(p, ["F-1", "F-2"], "OMI-2", "main")
        assert release(p, item="OMI-2", actor="main") == ["F-1", "F-2"]
        assert [f["key"] for f in list_findings(p, status="open", file="api/x.go")] == ["F-1", "F-2"]
