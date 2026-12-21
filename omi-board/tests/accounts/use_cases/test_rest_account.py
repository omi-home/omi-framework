"""omi_board.accounts.use_cases.rest_account: the rest time normalised to a board stamp, both fields logged."""
import pytest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.rest_account import rest_account
from omi_board.entry.wiring import accounts_ports
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    p = accounts_ports(conn)
    with transaction(conn):
        add_account(p, "A", "subscription", "t")
    yield conn, p
    conn.close()


def test_rest_normalises_and_clears(board):
    conn, p = board
    with transaction(conn):
        rest_account(p, "A", "2026-12-07T14:00:00+02:00", "limit", "t")
    row = p.accounts.account("A")
    assert (row["resting_until"], row["last_error"]) == ("2026-12-07T12:00:00.000Z", "limit")
    with transaction(conn):
        rest_account(p, "A", None, None, "t")
    row = p.accounts.account("A")
    assert (row["resting_until"], row["last_error"]) == (None, None)
    fields = [r[0] for r in conn.execute("SELECT field FROM settings_events WHERE name='A' ORDER BY id")]
    assert fields == ["account", "quota_source", "resting_until", "last_error", "resting_until", "last_error"]


def test_rest_refuses_a_time_without_zone(board):
    conn, p = board
    with pytest.raises(BoardError, match="time"):
        with transaction(conn):
            rest_account(p, "A", "2026-12-07T12:00:00", "limit", "t")
