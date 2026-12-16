"""omi_board.accounts.use_cases.remove_account: a pinned account stays, the others renumber."""
import pytest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.remove_account import remove_account
from omi_board.entry.wiring import accounts_ports, profiles_ports
from omi_board.profiles.use_cases.add_profile import add_profile
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    p = accounts_ports(conn)
    with transaction(conn):
        for name in ("A", "B", "C"):
            add_account(p, name, "subscription", "t", models=["opus"])
    yield conn, p
    conn.close()


def test_remove_renumbers_the_subscriptions_and_drops_the_models(board):
    conn, p = board
    with transaction(conn):
        remove_account(p, "A", "t")
    assert [(r["name"], r["priority"]) for r in (p.accounts.account(n) for n in p.accounts.subscription_names())] \
        == [("B", 1), ("C", 2)]
    # Only A's models dropped; B and C keep theirs.
    assert conn.execute("SELECT count(*) FROM account_models").fetchone()[0] == 2
    event = conn.execute(
        "SELECT field, old_value, new_value FROM settings_events ORDER BY id DESC LIMIT 1").fetchone()
    assert tuple(event) == ("account", "subscription", None)


def test_pinned_account_refused(board):
    conn, p = board
    with transaction(conn):
        add_profile(profiles_ports(conn), "pinned", "engineer", "opus", "high", "t", account="B")
    with pytest.raises(BoardError) as caught:
        with transaction(conn):
            remove_account(p, "B", "t")
    assert str(caught.value) == "account 'B' is pinned by profile pinned: unpin or remove it first"
    with pytest.raises(BoardError, match="^unknown account 'nope'$"):
        with transaction(conn):
            remove_account(p, "nope", "t")
