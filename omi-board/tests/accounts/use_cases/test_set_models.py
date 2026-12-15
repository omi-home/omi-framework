"""omi_board.accounts.use_cases.set_models: add and remove models, the fast model kept on the list."""
import pytest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.set_models import set_models
from omi_board.entry.wiring import accounts_ports
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    p = accounts_ports(conn)
    with transaction(conn):
        add_account(p, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d", models=["a"])
    yield conn, p
    conn.close()


def test_fast_model_follows_the_list(board):
    conn, p = board
    with transaction(conn):
        shown = set_models(p, "ds", "t", add=["b"], fast="b ")
    assert (shown["models"], shown["fast_model"]) == (["a", "b"], "b")
    with transaction(conn):
        shown = set_models(p, "ds", "t", remove=["b"])
    assert (shown["models"], shown["fast_model"]) == (["a"], None)
    with pytest.raises(BoardError, match="^fast model 'x' is not in account 'ds' models: a$"):
        with transaction(conn):
            set_models(p, "ds", "t", fast="x")
    with pytest.raises(BoardError, match="^account 'ds' has no model 'zz'$"):
        with transaction(conn):
            set_models(p, "ds", "t", remove=["zz"])


def test_fast_model_on_a_subscription(board):
    conn, p = board
    with transaction(conn):
        add_account(p, "A", "subscription", "t", secret="tok-A-0000", models=["sonnet", "opus", "haiku"])
    with pytest.raises(BoardError, match="x"):
        with transaction(conn):
            set_models(p, "A", "t", fast="x")
    with transaction(conn):
        shown = set_models(p, "A", "t", add=["claude-haiku-4-5"], fast="claude-haiku-4-5")
    assert shown["fast_model"] == "claude-haiku-4-5"
    with transaction(conn):
        shown = set_models(p, "A", "t", remove=["claude-haiku-4-5"])
    assert (shown["fast_model"], shown["models"]) == (None, ["sonnet", "opus", "haiku"])
