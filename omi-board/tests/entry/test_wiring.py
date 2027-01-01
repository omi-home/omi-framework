import subprocess
import sys

import pytest
from helpers import SCRIPTS, make_root

from omi_board.coordination.adapters.sqlite_coordination import SqliteCoordination
from omi_board.documents.adapters.doc_files import DocFiles
from omi_board.documents.adapters.sqlite_documents import SqliteDocuments
from omi_board.entry.wiring import (coordination_ports, documents_ports, field_feedback_ports, findings_ports,
                                    items_ports, milestones_ports, plans_ports)
from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
from omi_board.field_feedback.use_cases.adopt_item import adopt_item
from omi_board.findings.adapters.sqlite_findings import SqliteFindings
from omi_board.findings.use_cases.add_finding import add_finding
from omi_board.findings.use_cases.lifecycle import plan
from omi_board.findings.use_cases.list_findings import show as show_finding
from omi_board.items.adapters.sqlite_deleted_items import SqliteDeletedItems
from omi_board.items.adapters.sqlite_items import SqliteItems
from omi_board.milestones.adapters.sqlite_milestones import SqliteMilestones
from omi_board.plans.adapters.repo_files import RepoFiles
from omi_board.plans.adapters.sqlite_plans import SqlitePlans
from omi_board.items.adapters.template_files import TemplateFiles
from omi_board.items.use_cases.add_item import add_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def conn(tmp_path):
    board = open_board(make_root(tmp_path))
    yield board
    board.close()


def test_items_ports_binds_sqlite(conn):
    ports = items_ports(conn)
    assert isinstance(ports.items, SqliteItems)
    assert isinstance(ports.templates, TemplateFiles)
    assert isinstance(ports.deleted, SqliteDeletedItems)
    assert hasattr(ports.locks, "unlock")
    assert not hasattr(ports.templates, "root")
    with transaction(conn):
        add_item(ports, "OMI", "task", "T")
        assert ports.locks.unlock("OMI-1", "main") == []


def test_milestones_and_coordination_ports_bind_sqlite(conn):
    assert isinstance(milestones_ports(conn).milestones, SqliteMilestones)
    cp = coordination_ports(conn)
    assert isinstance(cp.coordination, SqliteCoordination)
    assert hasattr(cp.items, "get_item") and hasattr(cp.items, "log_event") and not isinstance(cp.items, SqliteItems)


def test_findings_ports_binds_sqlite(conn):
    fp = findings_ports(conn)
    assert isinstance(fp.findings, SqliteFindings)
    assert hasattr(fp.items, "get_item") and hasattr(fp.items, "log_event")


def test_documents_ports_binds_sqlite_and_files(conn):
    dp = documents_ports(conn)
    assert isinstance(dp.documents, SqliteDocuments)
    assert isinstance(dp.files, DocFiles)
    assert hasattr(dp.syncer, "sync")


def test_plans_ports_binds_sqlite_files_and_bridges(conn, tmp_path):
    pp = plans_ports(conn, tmp_path, tmp_path / "r")
    assert isinstance(pp.plans, SqlitePlans)
    assert isinstance(pp.files, RepoFiles) and not pp.files.has_repo()
    assert not isinstance(pp.items, SqliteItems) and hasattr(pp.items, "set_files")
    assert hasattr(pp.milestones, "exists") and hasattr(pp.documents, "sync")
    assert hasattr(pp.feedback, "status_of") and hasattr(pp.feedback, "set_plan_fixes")
    with transaction(conn):
        key = pp.items.add_item("OMI", "task", "T", body="", risk=None, level=None, repo=None, parent=None,
                                actor="main")
        assert pp.items.get_item(key)["title"] == "T"
        assert pp.milestones.exists("M1") is False


def test_field_feedback_ports_binds_sqlite_and_items(conn):
    fp = field_feedback_ports(conn)
    assert isinstance(fp.reports, SqliteReports)
    assert hasattr(fp.items, "sync_feature") and not hasattr(fp.items, "reports")


def test_adopting_the_only_sub_task_leaves_the_bug_open(conn):
    fp = field_feedback_ports(conn)
    with transaction(conn):
        bug = add_item(items_ports(conn), "OMI", "bug", "B")
        sub = add_item(items_ports(conn), "OMI", "task", "S", parent=bug)
    assert adopt_item(fp, sub) == "FB-1"
    assert fp.items.get_item(bug)["status"] == "todo"


def test_adopting_one_of_two_sub_tasks(conn):
    fp = field_feedback_ports(conn)
    findings = findings_ports(conn)
    with transaction(conn):
        bug = add_item(items_ports(conn), "OMI", "bug", "B")
        a = add_item(items_ports(conn), "OMI", "task", "A", parent=bug)
        add_item(items_ports(conn), "OMI", "task", "C", parent=bug)
        key = add_finding(findings, item=bug, repo=None, file="a.py", line_start=1,
                          line_end=None, severity="nit", text="nit", actor="main")
        plan(findings, [key], bug, "main")
    assert adopt_item(fp, a) == "FB-1"
    assert fp.items.get_item(bug)["status"] == "todo"
    found = show_finding(findings, key)
    assert (found["status"], found["fixed_by"]) == ("open", None)


def test_read_cost_and_profile_providers_come_from_the_quota_sources():
    # Catches: the read cost or the subscription providers loading the quota modules (OMI-385), or drifting from
    # the registry.
    code = ("import sys; from omi_board.entry import wiring; "
            "assert wiring._read_cost('claude-subscription') == '~8 input tokens per read'; "
            "assert wiring._read_cost(None) is None and wiring._read_cost('nope') is None; "
            "assert wiring._ProfileAccounts(None).providers() == ('claude-subscription',); "
            "sys.exit(any(m.startswith('omi_board.quota') for m in sys.modules))")
    r = subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-300:]
