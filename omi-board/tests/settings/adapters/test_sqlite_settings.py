"""omi_board.settings.adapters.sqlite_settings: stored settings and history rows."""
import pytest

from helpers import make_root

from omi_board.settings.adapters.sqlite_settings import SqliteSettings
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, SqliteSettings(conn)
    conn.close()


def test_settings_defaults_then_stored(board):
    conn, repo = board
    assert repo.settings_values()["max_parallel"] == 2
    with transaction(conn):
        repo.set_setting("max_parallel", "3", "t")
    assert repo.settings_values()["max_parallel"] == 3
    event = conn.execute("SELECT entity, name, field, old_value, new_value FROM settings_events").fetchone()
    assert tuple(event) == ("setting", "max_parallel", "value", "2", "3")


def test_history_is_the_latest_rows(board):
    conn, repo = board
    with transaction(conn):
        repo.set_setting("max_parallel", "3", "t")
        repo.set_setting("max_parallel", "4", "t")
    history = repo.history()
    assert [(h["field"], h["old"], h["new"]) for h in history] == [("value", "3", "4"), ("value", "2", "3")]
