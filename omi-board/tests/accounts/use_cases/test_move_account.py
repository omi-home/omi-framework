"""omi_board.accounts.use_cases.move_account: only a subscription moves; the others shift."""
import pytest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.move_account import move_account
from omi_board.entry.wiring import accounts_ports
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    p = accounts_ports(conn)
    with transaction(conn):
        for name in ("A", "B", "C"):
            add_account(p, name, "subscription", "t")
        add_account(p, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d")
    yield conn, p
    conn.close()


def test_move_account_renumbers_and_logs(board):
    conn, p = board
    with transaction(conn):
        move_account(p, "C", 1, "t")
    assert p.accounts.subscription_names() == ["C", "A", "B"]
    assert [r["priority"] for r in
            (p.accounts.account(n) for n in p.accounts.subscription_names())] == [1, 2, 3]
    event = conn.execute(
        "SELECT name, field, old_value, new_value FROM settings_events ORDER BY id DESC LIMIT 1").fetchone()
    assert tuple(event) == ("C", "priority", "3", "1")


def test_api_account_and_bad_priority_refused(board):
    conn, p = board
    with pytest.raises(BoardError, match="^account 'ds' is an api account"):
        with transaction(conn):
            move_account(p, "ds", 1, "t")
    with pytest.raises(BoardError, match="priority"):
        with transaction(conn):
            move_account(p, "C", "²", "t")


def test_move_by_show_order(board):
    conn, p = board
    with transaction(conn):
        move_account(p, "C", 1, "t")
    assert [(a["name"], a["priority"]) for a in
            (p.accounts.account_dict(p.accounts.account(n)) for n in p.accounts.subscription_names())] \
        == [("C", 1), ("A", 2), ("B", 3)]
