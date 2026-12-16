"""plans.use_cases.import_plan: a plan becomes a feature item and one task item per section, idempotently."""
import shutil
from pathlib import Path

import pytest
from helpers import workspace

from omi_board.entry.wiring import items_ports, plans_ports
from omi_board.items.use_cases.show_item import get_item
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


def test_import_plan_outside_docs_records_no_documents(board):
    conn, root, plan = board
    out = _import(conn, root, FIXTURE, repo="r")
    assert out["documents"] == {"added": [], "versioned": [], "missing": []}
    assert get_item(items_ports(conn), "OMI-1")["repo_path"] == "r"
