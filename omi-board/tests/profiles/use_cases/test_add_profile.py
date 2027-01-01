"""omi_board.profiles.use_cases.add_profile: a new profile, its pin and model checked."""
import pytest

from helpers import make_root

from omi_board.accounts.use_cases.add_account import add_account
from omi_board.entry.wiring import accounts_ports, profiles_ports
from omi_board.profiles.domain.defaults import DEFAULT_PROFILES
from omi_board.profiles.use_cases.add_profile import add_profile
from omi_board.profiles.use_cases.edit_profile import edit_profile
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, profiles_ports(conn)
    conn.close()


def sub(conn, name, **kwargs):
    kwargs.setdefault("models", ["sonnet", "opus", "haiku"])
    return add_account(accounts_ports(conn), name, "subscription", "t", secret=f"tok-{name}-0000", **kwargs)


def api(conn, name, price_in=None, price_out=None, model="m"):
    prices = {k: v for k, v in (("input", price_in), ("output", price_out)) if v is not None}
    return add_account(accounts_ports(conn), name, "api", "t", protocol="anthropic-messages", base_url="https://x",
                       secret="sk-abc12345", prices=prices, models=[model])


def test_add_profile_materialises_the_defaults(board):
    conn, p = board
    with transaction(conn):
        created = add_profile(p, "p", "engineer", "haiku", "low", "t")
    assert created["name"] == "p"
    low = {(x["role"], x["name"]) for x in p.profiles.all_profiles() if x["level"] == "low"}
    assert low == {("engineer", "engineer-low")}


def test_add_profile_duplicate_and_empty_name(board):
    conn, p = board
    with transaction(conn):
        add_profile(p, "p", "engineer", "haiku", "low", "t")
        with pytest.raises(BoardError, match="already exists"):
            add_profile(p, "p", "engineer", "haiku", "low", "t")
        with pytest.raises(BoardError, match="cannot be empty"):
            add_profile(p, " ", "engineer", "haiku", "low", "t")


def test_invalid_profile_role_error_is_quoted(board):
    conn, p = board
    with transaction(conn), pytest.raises(BoardError, match="role 'invalid' must be one of"):
        add_profile(p, "invalid-role", "invalid", "sonnet", "medium", "t")


def test_profile_pin_rules(board):
    conn, p = board
    with transaction(conn):
        add_account(accounts_ports(conn), "oa", "api", "t", protocol="openai-chat", base_url="https://x",
                    secret="sk-abc12345", models=["gpt-x"])
        with pytest.raises(BoardError, match="openai-chat"):
            add_profile(p, "p", "engineer", "gpt-x", "high", "t", account="oa")
        add_account(accounts_ports(conn), "ds", "api", "t", protocol="anthropic-messages", base_url="https://d",
                    secret="sk-abc12345", models=["deepseek-chat"])
        with pytest.raises(BoardError, match="opus"):
            add_profile(p, "p", "engineer", "opus", "high", "t", account="ds")
        add_profile(p, "p", "engineer", "deepseek-chat", "high", "t", account="ds")
    assert "p" in [x["name"] for x in p.profiles.all_profiles()]


def test_opencode_profile_needs_pin(board):
    conn, p = board
    with transaction(conn), pytest.raises(BoardError, match="opencode.*must pin an account"):
        add_profile(p, "oc", "engineer", "m1", "high", "t", harness="opencode")


def test_opencode_profile_pinned_openai_account(board):
    conn, p = board
    with transaction(conn):
        add_account(accounts_ports(conn), "oa", "api", "t", protocol="openai-chat", base_url="https://x",
                    secret="sk-abc12345", models=["m1"])
        add_profile(p, "oc", "engineer", "m1", "high", "t", harness="opencode", account="oa")
    assert "oc" in [x["name"] for x in p.profiles.all_profiles()]


def test_claudecode_cannot_pin_openai_account(board):
    conn, p = board
    with transaction(conn):
        add_account(accounts_ports(conn), "oa", "api", "t", protocol="openai-chat", base_url="https://x",
                    secret="sk-abc12345", models=["m1"])
        with pytest.raises(BoardError, match="cannot use account"):
            add_profile(p, "cc", "engineer", "m1", "high", "t", harness="claudecode", account="oa")


def test_unpinned_model_on_every_subscription(board):
    conn, p = board
    with transaction(conn):
        sub(conn, "A")
        with pytest.raises(BoardError, match="A"):
            add_profile(p, "x", "engineer", "claude-opus-5-5", "high", "t")


def test_default_position_api_by_price(board):
    # Catches: a new profile placed by insertion order, so an expensive API account is tried before a cheaper
    # one or before the subscription.
    conn, p = board

    def group(level="medium"):
        return [x["name"] for x in p.profiles.all_profiles() if (x["role"], x["level"]) == ("engineer", level)]

    with transaction(conn):
        api(conn, "dear", 1, 2)
        api(conn, "cheap", 0.27, 1.1)
        api(conn, "unknown")
        add_profile(p, "p-unknown", "engineer", "m", "low", "t", account="unknown")
        add_profile(p, "p-dear", "engineer", "m", "low", "t", account="dear")
        add_profile(p, "p-cheap", "engineer", "m", "low", "t", account="cheap")
        add_profile(p, "sub2", "engineer", "sonnet", "low", "t")
        assert group() == ["engineer", "sub2", "p-cheap", "p-dear", "p-unknown"]
        assert [x["position"] for x in p.profiles.all_profiles() if x["level"] == "medium"
                and x["role"] == "engineer"] == [1, 2, 3, 4, 5]
        add_profile(p, "lowp", "engineer", "m", "low", "t", account="dear", level="low")
        assert group(level="low") == ["engineer-low", "lowp"]
        edit_profile(p, "p-dear", "t", level="low")   # joins low at its default place
        assert group(level="low") == ["engineer-low", "lowp", "p-dear"]
        assert group() == ["engineer", "sub2", "p-cheap", "p-unknown"]


def test_upgraded_board_without_profiles_gets_low_defaults(board):
    # Catches: a board upgraded to the migration with no profile rows missing a low engineer or reviewer.
    conn, p = board
    assert conn.execute("SELECT count(*) FROM profiles").fetchone()[0] == 0
    with transaction(conn):
        add_profile(p, "p", "engineer", "haiku", "low", "t")
    low = {(x["role"], x["name"]) for x in p.profiles.all_profiles() if x["level"] == "low"}
    assert low == {("engineer", "engineer-low")}
    assert "reviewer-low" not in [x["name"] for x in DEFAULT_PROFILES]


def test_quality_control_role(board):
    conn, p = board
    with transaction(conn):
        qc = add_profile(p, "qc2", "quality-control-engineer", "opus", "high", "t", level="high")
        assert qc["role"] == "quality-control-engineer"
        add_account(accounts_ports(conn), "s", "subscription", "t", secret="tok-s-0000", models=["opus"])
        edit_profile(p, "qc2", "t", enabled=True)
    from omi_board.profiles.use_cases.pick import pick_for
    assert pick_for(p, "quality-control-engineer", "high", "2026-12-07T10:00:00Z")["profile"] == "qc2"
    with transaction(conn), pytest.raises(BoardError, match="profile qc2: model 'opus' is not in subscription 's2'"):
        add_account(accounts_ports(conn), "s2", "subscription", "t", secret="tok-s2-0000", models=["sonnet"])


def test_add_profile_checks_only_the_new_profile(board):
    # Catches: add failing because a stored default profile's model is not on the only subscription.
    # Migration 9 stores the defaults enabled (sonnet/opus); the only subscription has haiku, and the new
    # haiku profile must still succeed because add checks only the new profile.
    conn, p = board
    with transaction(conn):
        add_account(accounts_ports(conn), "only", "subscription", "t", secret="tok-only-0000", models=["haiku"])
        for name, role, model, effort, level in (
                ("engineer", "engineer", "sonnet", "medium", "medium"),
                ("engineer-deep", "engineer", "opus", "high", "high"),
                ("reviewer", "reviewer", "opus", "high", "high"),
                ("reviewer-medium", "reviewer", "sonnet", "medium", "medium"),
                ("engineer-low", "engineer", "sonnet", "low", "low")):
            conn.execute("INSERT INTO profiles(name, role, harness, model, effort, level, position, enabled)"
                         " VALUES (?,?,?,?,?,?,1,1)", (name, role, "claudecode", model, effort, level))
        created = add_profile(p, "mine", "engineer", "haiku", "low", "t")
    assert created["name"] == "mine" and created["model"] == "haiku"


def test_add_profile_normalises_off_hours(board):
    conn, p = board
    with transaction(conn):
        created = add_profile(p, "p", "engineer", "haiku", "low", "t", off_hours="Mon-Fri 8:00-11:00")
    assert created["off_hours"] == "mon-fri 08:00-11:00"
    assert next(x for x in p.profiles.all_profiles() if x["name"] == "engineer")["off_hours"] is None


def test_add_profile_invalid_off_hours_stores_nothing(board):
    conn, p = board
    with pytest.raises(BoardError, match="must end after it starts"):
        add_profile(p, "p", "engineer", "haiku", "low", "t", off_hours="mon-fri 11:00-08:00")
    assert conn.execute("SELECT count(*) FROM profiles").fetchone()[0] == 0


def test_add_profile_shape_error_before_unknown_account(board):
    # Catches: an unknown pinned account reported before the profile's own shape (role) error.
    conn, p = board
    with transaction(conn), pytest.raises(BoardError, match="role 'bogus' must be one of"):
        add_profile(p, "x", "bogus", "sonnet", "low", "t", account="nope")
