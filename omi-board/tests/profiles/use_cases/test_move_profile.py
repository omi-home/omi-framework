"""omi_board.profiles.use_cases.move_profile: position inside role + level."""
import pytest

from helpers import make_root

from omi_board.entry.wiring import profiles_ports, settings_ports
from omi_board.profiles.use_cases.add_profile import add_profile
from omi_board.profiles.use_cases.move_profile import move_profile
from omi_board.settings.use_cases.show import show
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

NOW = "2026-12-07T10:00:00Z"


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, profiles_ports(conn)
    conn.close()


def test_move_profile(board):
    # Catches: a move that leaves two profiles on one position or is not in the history.
    conn, p = board

    def group():
        return [x["name"] for x in p.profiles.all_profiles() if (x["role"], x["level"]) == ("engineer", "medium")]

    with transaction(conn):
        for name in ("b", "c"):
            add_profile(p, name, "engineer", "sonnet", "low", "t")
        assert group() == ["engineer", "b", "c"]
        move_profile(p, "c", 1, "t")
        assert group() == ["c", "engineer", "b"]
        assert [x["position"] for x in p.profiles.all_profiles() if x["level"] == "medium"
                and x["role"] == "engineer"] == [1, 2, 3]
        assert ("c", "position", "3", "1") in [(h["name"], h["field"], h["old"], h["new"])
                                               for h in show(settings_ports(conn), NOW)["history"]]
        move_profile(p, "c", 9, "t")
        assert group() == ["engineer", "b", "c"]
        for bad in (0, "x", True):
            with pytest.raises(BoardError, match="position"):
                move_profile(p, "c", bad, "t")
