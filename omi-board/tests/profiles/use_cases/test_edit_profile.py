"""omi_board.profiles.use_cases.edit_profile: edits, checks and history."""
import pytest

from helpers import make_root

from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.set_models import set_models
from omi_board.entry.wiring import accounts_ports, profiles_ports, settings_ports
from omi_board.profiles.use_cases.add_profile import add_profile
from omi_board.profiles.use_cases.edit_profile import edit_profile
from omi_board.settings.use_cases.show import show
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

NOW = "2026-12-07T10:00:00Z"


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, profiles_ports(conn)
    conn.close()


def shown_history(conn):
    return show(settings_ports(conn), NOW)["history"]


def test_off_profile_skips_model_check(board):
    conn, p = board
    with transaction(conn):
        add_profile(p, "x", "engineer", "m9", "high", "t", level="medium")
        edit_profile(p, "x", "t", enabled=False)
        add_account(accounts_ports(conn), "s", "subscription", "t", secret="tok-s-0000", models=["sonnet", "opus"])
    assert not next(x for x in p.profiles.all_profiles() if x["name"] == "x")["enabled"]


def test_turning_on_rechecks(board):
    conn, p = board
    with transaction(conn):
        add_profile(p, "x", "engineer", "m9", "high", "t", level="medium")
        edit_profile(p, "x", "t", enabled=False)
        add_account(accounts_ports(conn), "s", "subscription", "t", secret="tok-s-0000", models=["sonnet", "opus"])
        with pytest.raises(BoardError, match="model 'm9' is not in subscription 's'"):
            edit_profile(p, "x", "t", enabled=True)
    assert not next(x for x in p.profiles.all_profiles() if x["name"] == "x")["enabled"]


def test_off_profile_checks_harness(board):
    conn, p = board
    with transaction(conn):
        edit_profile(p, "engineer", "t", enabled=False)
        with pytest.raises(BoardError, match="unknown harness"):
            edit_profile(p, "engineer", "t", harness="nope")


def test_off_profile_checks_model_not_empty(board):
    conn, p = board
    with transaction(conn):
        edit_profile(p, "engineer", "t", enabled=False)
        with pytest.raises(BoardError, match="model cannot be empty"):
            edit_profile(p, "engineer", "t", model=" ")


def test_off_profile_checks_role(board):
    conn, p = board
    with transaction(conn):
        edit_profile(p, "engineer", "t", enabled=False)
        with pytest.raises(BoardError):   # a BoardError, not the table's sqlite3.IntegrityError
            edit_profile(p, "engineer", "t", role="boss")


def test_off_profile_opencode_needs_pin(board):
    conn, p = board
    with transaction(conn):
        edit_profile(p, "engineer", "t", enabled=False)
        with pytest.raises(BoardError, match="opencode.*must pin an account"):
            edit_profile(p, "engineer", "t", harness="opencode")


def test_profile_off_logged(board):
    conn, p = board
    with transaction(conn):
        for profile in p.profiles.all_profiles():
            if profile["name"] in ("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low"):
                edit_profile(p, profile["name"], "t", enabled=True)
        edit_profile(p, "engineer", "t", enabled=False)
    assert ("enabled", "True", "False") in [(h["field"], h["old"], h["new"]) for h in shown_history(conn)]
    assert all(x["enabled"] for x in p.profiles.all_profiles()
               if x["name"] not in ("engineer", "quality-control-engineer"))


def test_last_profile_may_be_turned_off(board):
    # Catches: turning off the last engineer refused instead of pick failing with a quota stop.
    conn, p = board
    with transaction(conn):
        add_account(accounts_ports(conn), "s", "subscription", "t", secret="tok-s-0000",
                    models=["sonnet", "opus", "haiku"])
        for profile in p.profiles.all_profiles():
            if profile["name"] == "engineer":
                edit_profile(p, "engineer", "t", enabled=True)
        shown = edit_profile(p, "engineer", "t", enabled=False)
    assert not shown["enabled"]
    from omi_board.profiles.use_cases.pick import pick_for
    with pytest.raises(BoardError, match="no engineer profile of level medium can run"):
        pick_for(p, "engineer", "medium", NOW)


def test_required_names_free(board):
    # Catches: profile names still locked, or omi-squad left without any engineer or reviewer profile.
    conn, p = board
    from omi_board.profiles.use_cases.remove_profile import remove_profile
    with transaction(conn):
        edit_profile(p, "engineer", "t", rename="cheap")
    with transaction(conn):
        remove_profile(p, "engineer-deep", "t")
    with transaction(conn):
        remove_profile(p, "reviewer", "t")
    with transaction(conn):
        remove_profile(p, "engineer-low", "t")
    with pytest.raises(BoardError, match="^omi-squad needs at least one reviewer profile$"):
        with transaction(conn):
            remove_profile(p, "reviewer-medium", "t")
    with pytest.raises(BoardError, match="^omi-squad needs at least one engineer profile$"):
        with transaction(conn):
            edit_profile(p, "cheap", "t", role="reviewer")
    assert sorted(x["name"] for x in p.profiles.all_profiles()) == \
        ["cheap", "quality-control-engineer", "reviewer-medium"]


def test_profile_level_checked(board):
    conn, p = board
    with transaction(conn), pytest.raises(BoardError, match="level 'huge' must be low, medium or high"):
        add_profile(p, "x", "engineer", "sonnet", "low", "t", level="huge")


def test_edit_off_hours_and_history(board):
    conn, p = board

    def stored():
        return next(x for x in p.profiles.all_profiles() if x["name"] == "engineer")["off_hours"]

    def history():
        return [(h["field"], h["old"], h["new"]) for h in shown_history(conn)]

    with transaction(conn):
        edit_profile(p, "engineer", "t", off_hours="Mon-Fri 8:00-11:00")
        assert stored() == "mon-fri 08:00-11:00"
        edit_profile(p, "engineer", "t", model="haiku")
    assert stored() == "mon-fri 08:00-11:00"
    assert ("off_hours", None, "mon-fri 08:00-11:00") in history()
    count = len([h for h in history() if h[0] == "off_hours"])
    with transaction(conn):
        edit_profile(p, "engineer", "t", off_hours="MON-FRI 08:00-11:00")
    assert len([h for h in history() if h[0] == "off_hours"]) == count
    with transaction(conn):
        edit_profile(p, "engineer", "t", off_hours="none")
    assert stored() is None
    assert ("off_hours", "mon-fri 08:00-11:00", None) in history()
    with transaction(conn):
        edit_profile(p, "engineer", "t", off_hours="sat 9:00-10:00")
    with transaction(conn):
        edit_profile(p, "engineer", "t", off_hours=None)
    assert stored() is None
    assert ("off_hours", "sat 09:00-10:00", None) in history()


def test_edit_invalid_off_hours_stores_nothing(board):
    conn, p = board
    with pytest.raises(BoardError, match="must end after it starts"):
        edit_profile(p, "engineer", "t", off_hours="mon-fri 11:00-08:00")
    assert next(x for x in p.profiles.all_profiles() if x["name"] == "engineer")["off_hours"] is None
    assert not [h for h in shown_history(conn) if h["field"] == "off_hours"]


def test_edit_unknown_field_and_profile(board):
    conn, p = board
    with transaction(conn):
        with pytest.raises(BoardError, match="cannot edit profile field"):
            edit_profile(p, "engineer", "t", colour="red")
        with pytest.raises(BoardError, match="unknown profile 'nope'"):
            edit_profile(p, "nope", "t", enabled=True)
