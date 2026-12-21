"""omi_board.accounts.use_cases.edit_account: changed fields logged, secret replaced, rename keeps the runs."""
import pytest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.edit_account import edit_account
from omi_board.entry.wiring import accounts_ports, items_ports, runs_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.runs.use_cases.record_run import start_run
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    with transaction(conn):
        add_account(accounts_ports(conn), "ds", "api", "t", protocol="anthropic-messages",
                    base_url="https://d", secret="sk-abc12345")
    yield conn
    conn.close()


def history(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT field, old_value, new_value FROM settings_events ORDER BY id")]


def test_edit_logs_each_changed_field_and_resets_auth_header_with_the_protocol(board):
    conn = board
    p = accounts_ports(conn)
    with transaction(conn):
        edited = edit_account(p, "ds", "t", auth_header="x-api-key", enabled=False, prices={"input": 0.5})
    assert (edited["auth_header"], edited["enabled"], edited["prices"]["input"]) == ("x-api-key", False, 0.5)
    with transaction(conn):
        edited = edit_account(p, "ds", "t", protocol="openai-chat")
    assert (edited["protocol"], edited["auth_header"]) == ("openai-chat", None)
    assert history(conn)[-5:] == [("auth_header", "bearer", "x-api-key"), ("enabled", "True", "False"),
                                  ("price_input", None, "0.5"), ("protocol", "anthropic-messages", "openai-chat"),
                                  ("auth_header", "x-api-key", None)]


def test_secret_replaced_and_cleared_logs_changed_never_the_value(board):
    conn = board
    p = accounts_ports(conn)
    with transaction(conn):
        edited = edit_account(p, "ds", "t", secret="sk-xyz98765")
    assert edited["secret_hint"] == "...8765"
    with transaction(conn):
        edited = edit_account(p, "ds", "t", secret=None)
    assert edited["has_secret"] is False
    assert [h for h in history(conn) if h[0] == "secret"] == [("secret", None, "changed"),
                                                             ("secret", "changed", "changed"),
                                                             ("secret", "changed", None)]


def test_rename_moves_run_history_and_refuses_a_taken_name(board):
    conn = board
    p = accounts_ports(conn)
    with transaction(conn):
        key = add_item(items_ports(conn), "OMI", "task", "t")
        start_run(runs_ports(conn), key, account="ds")
        add_account(p, "other", "api", "t", protocol="openai-chat", base_url="https://x")
        edited = edit_account(p, "ds", "t", rename=" deep ")
    assert edited["name"] == "deep"
    assert [r[0] for r in conn.execute("SELECT account FROM agent_runs")] == ["deep"]
    with pytest.raises(BoardError, match="^account 'other' already exists$"):
        with transaction(conn):
            edit_account(p, "deep", "t", rename="other")
    with pytest.raises(BoardError, match="^cannot edit account field kind$"):
        with transaction(conn):
            edit_account(p, "deep", "t", kind="subscription")


def test_rename_moves_every_run_of_the_account(board):
    # Catches: runs of a renamed account left under a name no account has any more.
    conn = board
    p = accounts_ports(conn)
    with transaction(conn):
        add_account(p, "A", "subscription", "t")
        add_account(p, "C", "subscription", "t")
        key = add_item(items_ports(conn), "OMI", "task", "t")
        for account in ("A", "A", "C"):
            start_run(runs_ports(conn), key, account=account)
        edit_account(p, "A", "t", rename="B")
    assert [r[0] for r in conn.execute("SELECT account FROM agent_runs ORDER BY id")] == ["B", "B", "C"]


def test_quota_fields_checked_on_the_merged_values_and_logged(board):
    conn = board
    p = accounts_ports(conn)
    with pytest.raises(BoardError, match="^min_balance needs a balance quota source$"):
        with transaction(conn):
            edit_account(p, "ds", "t", min_balance=5)
    with pytest.raises(BoardError, match="^quota_url must start with https://$"):
        with transaction(conn):
            edit_account(p, "ds", "t", quota_url="http://x")
    with pytest.raises(BoardError, match="^quota source 'claude-subscription' is for subscription accounts, not api$"):
        with transaction(conn):
            edit_account(p, "ds", "t", quota_source="claude-subscription")
    with transaction(conn):
        add_account(p, "sub", "subscription", "t", secret="tok-0000")
    with pytest.raises(BoardError, match="reads a fixed URL: no quota_url"):
        with transaction(conn):
            edit_account(p, "sub", "t", quota_url="https://x.example/usage")
    before = len(history(conn))
    with transaction(conn):
        edited = edit_account(p, "sub", "t", quota_source=None)
    assert edited["quota_source"] is None and edited["read_cost"] is None
    with transaction(conn):
        edited = edit_account(p, "sub", "t", quota_source=" claude-subscription ")
    assert edited["quota_source"] == "claude-subscription"
    with transaction(conn):
        edit_account(p, "sub", "t", quota_source="claude-subscription")   # unchanged: no event
    assert history(conn)[before:] == [("quota_source", "claude-subscription", None),
                                      ("quota_source", None, "claude-subscription")]


def test_balance_fields_set_and_cleared(board, monkeypatch):
    from omi_board.shared.domain import quota_sources
    monkeypatch.setitem(quota_sources.QUOTA_SOURCES, "x-account", {
        "label": "x", "shape": "balance", "kind": "api", "read_cost": "free", "suggest_hosts": (),
        "default_url": "{base_url}/account"})
    conn = board
    p = accounts_ports(conn)
    before = len(history(conn))
    with transaction(conn):
        edited = edit_account(p, "ds", "t", quota_source="x-account", min_balance=5, quota_url="https://y.example/a")
    assert (edited["quota_source"], edited["min_balance"], edited["quota_url"], edited["read_cost"]) == \
        ("x-account", 5, "https://y.example/a", "free")
    with transaction(conn):
        edited = edit_account(p, "ds", "t", quota_source=None, min_balance=None, quota_url=None)
    assert (edited["quota_source"], edited["min_balance"], edited["quota_url"]) == (None, None, None)
    assert history(conn)[before:] == [("quota_source", None, "x-account"), ("min_balance", None, "5.0"),
                                      ("quota_url", None, "https://y.example/a"),
                                      ("quota_source", "x-account", None), ("min_balance", "5.0", None),
                                      ("quota_url", "https://y.example/a", None)]
