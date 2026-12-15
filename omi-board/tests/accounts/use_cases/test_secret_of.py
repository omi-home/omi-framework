"""omi_board.accounts.use_cases.secret_of: the opened secret, or a refusal that names the account."""
import pytest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.secret_of import secret_of
from omi_board.entry.wiring import accounts_ports
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    p = accounts_ports(conn)
    with transaction(conn):
        add_account(p, "A", "subscription", "t", secret="sk-abc12345")
        add_account(p, "empty", "subscription", "t")
    yield conn, p
    conn.close()


def test_secret_of_opens_the_sealed_secret(board):
    assert secret_of(board[1], "A") == "sk-abc12345"


def test_secret_of_refuses_no_secret_and_unknown(board):
    with pytest.raises(BoardError, match="^account 'empty' has no secret$"):
        secret_of(board[1], "empty")
    with pytest.raises(BoardError, match="^unknown account 'nope'$"):
        secret_of(board[1], "nope")
