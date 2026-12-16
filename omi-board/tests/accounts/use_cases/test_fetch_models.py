"""omi_board.accounts.use_cases.fetch_models: the stored account and its opened secret go to the catalog."""
from dataclasses import replace

import pytest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.fetch_models import for_account
from omi_board.entry.wiring import accounts_ports
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


class FakeCatalog:
    def __init__(self):
        self.calls = []

    def fetch(self, account, secret):
        self.calls.append((account["name"], account["protocol"], account["base_url"], secret))
        return ["m1", "m2"]


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    p = accounts_ports(conn)
    with transaction(conn):
        add_account(p, "rv", "api", "t", protocol="openai-chat", base_url="https://x/v1", secret="sk-key-0000")
        add_account(p, "empty", "subscription", "t")
    yield conn, p
    conn.close()


def test_for_account_fetches_with_the_secret_and_saves_nothing(board):
    conn, p = board
    catalog = FakeCatalog()
    assert for_account(replace(p, catalog=catalog), "rv") == ["m1", "m2"]
    assert catalog.calls == [("rv", "openai-chat", "https://x/v1", "sk-key-0000")]
    assert p.accounts.models(p.accounts.account("rv")["id"]) == []


def test_for_account_without_secret_refused(board):
    _, p = board
    with pytest.raises(BoardError, match="^account 'empty' has no secret$"):
        for_account(p, "empty")
