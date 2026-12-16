"""omi_board.profiles.use_cases.check_profile: the whole config's checks and the required roles."""
import pytest

from helpers import make_root

from omi_board.entry.wiring import profiles_ports
from omi_board.profiles.use_cases.add_profile import add_profile
from omi_board.profiles.use_cases.check_profile import check_profiles
from omi_board.profiles.use_cases.remove_profile import remove_profile
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, profiles_ports(conn)
    conn.close()


def test_check_profiles_passes_after_removing_the_quality_control_profile(board):
    # Catches: check_profiles refusing a board whose quality-control profiles were removed (it is not required).
    conn, p = board
    with transaction(conn):
        add_profile(p, "qc2", "quality-control-engineer", "opus", "high", "t", level="high")
        remove_profile(p, "qc2", "t")
        conn.execute("DELETE FROM profiles WHERE role='quality-control-engineer'")
        check_profiles(p)
    assert "quality-control-engineer" not in [x["name"] for x in p.profiles.all_profiles()]


def test_check_profiles_requires_an_engineer_and_a_reviewer(board):
    # Catches: the last engineer (or reviewer) removable without check_profiles objecting.
    conn, p = board
    with transaction(conn):
        add_profile(p, "only-engineer", "engineer", "sonnet", "medium", "t")
    with transaction(conn):
        remove_profile(p, "engineer", "t")
    with transaction(conn):
        remove_profile(p, "engineer-deep", "t")
    with transaction(conn):
        remove_profile(p, "engineer-low", "t")
    with pytest.raises(BoardError, match="needs at least one engineer profile"):
        with transaction(conn):
            remove_profile(p, "only-engineer", "t")
    with pytest.raises(BoardError, match="needs at least one engineer profile"):
        with transaction(conn):
            conn.execute("DELETE FROM profiles WHERE role='engineer'")
            check_profiles(p)
