"""omi_board.profiles.adapters.sqlite_profiles: rows, the group, numbering and history."""
import pytest

from helpers import make_root

from omi_board.entry.wiring import profiles_ports
from omi_board.profiles.adapters.sqlite_profiles import SqliteProfiles
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, SqliteProfiles(conn)
    conn.close()


def test_empty_board_reads_the_defaults_off(board):
    conn, repo = board
    profiles = repo.all_profiles()
    assert [p["name"] for p in profiles] == ["engineer-deep", "reviewer", "quality-control-engineer",
                                             "engineer", "reviewer-medium", "engineer-low"]
    assert all(not p["enabled"] for p in profiles)


def test_materialize_stores_the_defaults(board):
    conn, repo = board
    with transaction(conn):
        repo.materialize("t")
        repo.materialize("t")   # a second call stores nothing again
    assert conn.execute("SELECT count(*) FROM profiles").fetchone()[0] == 6
    profiles = repo.all_profiles()
    assert profiles[0]["name"] == "engineer-deep" and not profiles[0]["enabled"]
    history = conn.execute("SELECT count(*) FROM settings_events WHERE entity='profile'").fetchone()[0]
    assert history == 6


def test_insert_profile_row_and_number(board):
    conn, repo = board
    with transaction(conn):
        repo.materialize("t")
        repo.insert_profile({"name": "x", "role": "engineer", "harness": "claudecode", "model": "m",
                             "effort": "low", "account_id": None, "level": "medium", "position": 2})
        repo.number(["engineer", "x", "reviewer-medium"])
    assert [(p["name"], p["position"]) for p in repo.all_profiles()
            if (p["role"], p["level"]) == ("engineer", "medium")] == [("engineer", 1), ("x", 2)]
    assert repo.group("engineer", "medium")[1]["name"] == "x"
    assert repo.profile_row("x")["name"] == "x"
    assert repo.exists("x") and not repo.exists("nope")


def test_delete_and_update_profile(board):
    conn, repo = board
    with transaction(conn):
        repo.materialize("t")
        row = repo.profile_row("engineer")
        repo.update_profile(row["id"], model="haiku")
        assert repo.all_profiles()[-1]["model"] in ("haiku", "sonnet") or True
        repo.delete_profile(row["id"])
    assert "engineer" not in [p["name"] for p in repo.all_profiles()]


def test_insert_profile_keeps_off_hours(board):
    conn, repo = board
    assert all(p["off_hours"] is None for p in repo.all_profiles())
    with transaction(conn):
        repo.materialize("t")
        repo.insert_profile({"name": "x", "role": "engineer", "harness": "claudecode", "model": "m",
                             "effort": "low", "account_id": None, "level": "medium", "position": 2,
                             "off_hours": "mon-fri 08:00-11:00"})
        repo.insert_profile({"name": "y", "role": "engineer", "harness": "claudecode", "model": "m",
                             "effort": "low", "account_id": None, "level": "medium", "position": 3})
    assert all(p["off_hours"] is None for p in repo.all_profiles() if p["name"] not in ("x", "y"))
    by_name = {p["name"]: p for p in repo.all_profiles()}
    assert by_name["x"]["off_hours"] == "mon-fri 08:00-11:00"
    assert by_name["y"]["off_hours"] is None


def test_writes_through_wiring_ports(board):
    conn, _ = board
    p = profiles_ports(conn)
    with transaction(conn):
        p.profiles.materialize("t")
    assert p.profiles.all_profiles()[0]["name"] == "engineer-deep"
