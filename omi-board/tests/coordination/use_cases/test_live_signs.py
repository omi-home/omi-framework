import re

import pytest
from helpers import make_root

from omi_board.coordination.use_cases.live_signs import beat, clear, live_signs
from omi_board.entry.wiring import coordination_ports, items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

STAMP = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    ip, cp = items_ports(conn), coordination_ports(conn)
    with transaction(conn):
        add_item(ip, "OMI", "task", "Alpha")
        add_item(ip, "OMI", "task", "Beta")
    yield conn, ip, cp
    conn.close()


def test_beat_two_items_and_second_beat_replaces_state(board):
    conn, _, cp = board
    with transaction(conn):
        beat(cp, {"OMI-1": ("working", None, None), "OMI-2": ("waiting_slot", None, None)})
    signs = live_signs(cp)
    assert set(signs) == {"OMI-1", "OMI-2"}
    assert signs["OMI-1"]["state"] == "working"
    assert signs["OMI-2"]["state"] == "waiting_slot"
    assert re.match(STAMP, signs["OMI-1"]["at"])
    first_at = signs["OMI-1"]["at"]
    with transaction(conn):
        beat(cp, {"OMI-1": ("waiting_slot", None, None)})
    # timestamps are millisecond stamps; the second beat may share the first one's
    # millisecond when the calls run back to back, so only the state change is strict here.
    signs = live_signs(cp)
    assert signs["OMI-1"]["state"] == "waiting_slot"
    assert signs["OMI-2"]["state"] == "waiting_slot"
    assert re.match(STAMP, signs["OMI-1"]["at"])
    assert signs["OMI-1"]["at"] >= first_at


def test_clear_one_and_key_without_sign(board):
    conn, _, cp = board
    with transaction(conn):
        beat(cp, {"OMI-1": ("working", None, None), "OMI-2": ("working", None, None)})
        clear(cp, ["OMI-1"])
    assert set(live_signs(cp)) == {"OMI-2"}
    with transaction(conn):
        clear(cp, ["OMI-1"])  # no sign of its own: no error
    assert set(live_signs(cp)) == {"OMI-2"}
    with transaction(conn):
        with pytest.raises(BoardError):   # not an item at all: refused (the caller's transaction rolls back)
            clear(cp, ["OMI-9"])


def test_unknown_state_errors_and_writes_nothing(board):
    conn, _, cp = board
    with transaction(conn):
        with pytest.raises(BoardError) as exc:
            beat(cp, {"OMI-1": ("idle", None, None)})
    assert str(exc.value) == "unknown live state 'idle'; known: working, waiting_slot"
    assert live_signs(cp) == {}


def test_unknown_key_with_good_one_writes_nothing(board):
    conn, _, cp = board
    with transaction(conn):
        with pytest.raises(BoardError):
            beat(cp, {"OMI-1": ("working", None, None), "OMI-9": ("working", None, None)})
    assert live_signs(cp) == {}


def test_no_item_event(board):
    conn, ip, cp = board
    before = {k: len(history(ip, k)) for k in ("OMI-1", "OMI-2")}
    with transaction(conn):
        beat(cp, {"OMI-1": ("working", None, None)})
        clear(cp, ["OMI-1"])
    assert {k: len(history(ip, k)) for k in ("OMI-1", "OMI-2")} == before


def test_beat_carries_a_count_and_a_later_beat_without_it_clears_it(board):
    # Catches: a sign dropping its count or keeping an old count after a beat without one.
    conn, _, cp = board
    with transaction(conn):
        beat(cp, {"OMI-1": ("working", 14, 36)})
    sign = live_signs(cp)["OMI-1"]
    assert (sign["state"], sign["done"], sign["total"]) == ("working", 14, 36)
    with transaction(conn):
        beat(cp, {"OMI-1": ("working", None, None)})
    sign = live_signs(cp)["OMI-1"]
    assert (sign["state"], sign["done"], sign["total"]) == ("working", None, None)
