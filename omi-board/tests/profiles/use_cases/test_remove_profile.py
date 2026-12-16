"""omi_board.profiles.use_cases.remove_profile: removal renumbers and keeps a required role."""
import pytest

from helpers import make_root

from omi_board.entry.wiring import profiles_ports
from omi_board.profiles.use_cases.add_profile import add_profile
from omi_board.profiles.use_cases.remove_profile import remove_profile
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, profiles_ports(conn)
    conn.close()


def test_remove_profile_renumbers(board):
    conn, p = board
    with transaction(conn):
        add_profile(p, "b", "engineer", "sonnet", "low", "t")
        add_profile(p, "c", "engineer", "sonnet", "low", "t")
        remove_profile(p, "b", "t")
    group = [x for x in p.profiles.all_profiles() if (x["role"], x["level"]) == ("engineer", "medium")]
    assert [(x["name"], x["position"]) for x in group] == [("engineer", 1), ("c", 2)]


def test_remove_last_required_role_refused(board):
    conn, p = board
    with transaction(conn):
        remove_profile(p, "engineer", "t")
    with transaction(conn):
        remove_profile(p, "engineer-deep", "t")
    with transaction(conn), pytest.raises(BoardError, match="^omi-squad needs at least one engineer profile$"):
        remove_profile(p, "engineer-low", "t")
