"""omi_board.settings.use_cases.set_setting: a setting checked, stored and logged."""
import pytest

from helpers import make_root

from omi_board.entry.wiring import settings_ports
from omi_board.settings.use_cases.set_setting import set_setting
from omi_board.settings.use_cases.show import show
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

NOW = "2026-12-07T10:00:00Z"


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, settings_ports(conn)
    conn.close()


def test_settings_rules(board):
    conn, p = board
    with transaction(conn):
        set_setting(p, "max_parallel", "3", "t")
        set_setting(p, "quota_threshold", 80, "t")
    assert show(p, NOW)["settings"]["max_parallel"] == 3
    assert show(p, NOW)["settings"]["quota_threshold"] == 80
    for key, value in (("runner", "local"), ("max_parallel", "0"), ("max_attempts", "1.5"),
                       ("quota_threshold", "101"), ("quota_threshold", "0"), ("colour", "red"),
                       ("max_parallel", "²")):
        with transaction(conn), pytest.raises(BoardError):
            set_setting(p, key, value, "t")


def test_gate_slots_setting(board):
    # Catches: gate_slots missing from the defaults, accepting values outside 1..8, or a refusal text that differs.
    conn, p = board
    assert show(p, NOW)["settings"]["gate_slots"] == 2
    with transaction(conn):
        set_setting(p, "gate_slots", "3", "t")
    assert show(p, NOW)["settings"]["gate_slots"] == 3
    for value in ("0", "9"):
        with transaction(conn), pytest.raises(BoardError) as cm:
            set_setting(p, "gate_slots", value, "t")
        assert str(cm.value) == f"gate_slots '{value}' must be a whole number 1..8"


def test_quota_refresh_minutes_setting(board):
    # Catches: the poller's interval missing from the defaults, refused by the table, or allowing a negative
    # or over-a-day value (0 turns the poller off).
    conn, p = board
    assert show(p, NOW)["settings"]["quota_refresh_minutes"] == 10
    for value in ("0", "1440"):
        with transaction(conn):
            set_setting(p, "quota_refresh_minutes", value, "t")
        assert show(p, NOW)["settings"]["quota_refresh_minutes"] == int(value)
    for value in ("-1", "1441", "x"):
        with transaction(conn), pytest.raises(BoardError) as cm:
            set_setting(p, "quota_refresh_minutes", value, "t")
        assert str(cm.value) == f"quota_refresh_minutes '{value}' must be a whole number 0..1440"


def test_quality_control_docker_setting(board):
    # Catches: the key refused by the table, or `show` not giving the stored word.
    conn, p = board
    assert show(p, NOW)["settings"]["quality_control_docker"] == "off"
    with transaction(conn):
        set_setting(p, "quality_control_docker", "on", "t")
    assert show(p, NOW)["settings"]["quality_control_docker"] == "on"


def test_quota_stop_setting(board):
    # Catches: the key refused by the table, or `show` not giving the stored word.
    conn, p = board
    assert show(p, NOW)["settings"]["quota_stop"] == "off"
    with transaction(conn):
        set_setting(p, "quota_stop", "on", "t")
    assert show(p, NOW)["settings"]["quota_stop"] == "on"
    with transaction(conn), pytest.raises(BoardError) as cm:
        set_setting(p, "quota_stop", "yes", "t")
    assert str(cm.value) == "quota_stop 'yes' must be on or off"


def test_account_pick_setting(board):
    conn, p = board
    assert show(p, NOW)["settings"]["account_pick"] == "priority"
    with transaction(conn):
        set_setting(p, "account_pick", "least_used", "t")
    assert show(p, NOW)["settings"]["account_pick"] == "least_used"
    with pytest.raises(BoardError, match="must be one of priority, least_used, round_robin"):
        set_setting(p, "account_pick", "random", "t")
