"""omi_board.profiles.use_cases.check_profile: the whole config's checks and the required roles."""
from dataclasses import replace

import pytest

from helpers import make_root

from omi_board.entry.wiring import profiles_ports
from omi_board.profiles.ports import Ports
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


class FakeAccounts:
    """Accounts port fake: pins/subscriptions from canned rows, providers from the read."""

    def __init__(self, providers=("claude-subscription",), accounts=None, models=None, subscriptions=None):
        self._providers, self.accounts, self.models, self.subscriptions = providers, accounts or {}, models or {}, subscriptions or []
        self.calls = []

    def providers(self):
        return self._providers

    def account(self, name):
        self.calls.append(("account", name))
        row = self.accounts[name]
        return row

    def subscription_accounts(self):
        self.calls.append(("subscriptions",))
        return self.subscriptions

    def models_for(self, account_id):
        return self.models.get(account_id, [])


def _profile(name="eng", account=None, enabled=True, model="opus"):
    return {"name": name, "role": "engineer", "harness": "claudecode", "model": model, "effort": "medium",
            "level": "medium", "account": account, "enabled": enabled, "position": 1}


def _ports(profiles, fake):
    class Repo:
        def all_profiles(self): return profiles
    return Ports(profiles=Repo(), accounts=fake, settings=None, runs=None)


def test_check_profiles_with_fake_accounts_port_gathers_inputs():
    # Catches: check inputs gathered in wiring (check_inputs closure) instead of check_profile.py behind port reads.
    row = {"id": 7, "name": "sub", "kind": "subscription", "protocol": None, "accounts": ["claude-subscription"]}
    fake = FakeAccounts(accounts={"sub": row}, models={7: ["opus"]}, subscriptions=[row])
    profiles = [_profile(account="sub"), _profile("rev", account=None)]
    profiles[1]["role"] = "reviewer"
    p = _ports(profiles, fake)
    check_profiles(p)   # does not raise: pinned model on account, unpinned model on subscription
    assert ("account", "sub") in fake.calls


def test_check_profiles_with_fake_accounts_port_raises_pin_model():
    # Catches: a pinned profile whose model is not on the account passing when inputs are gathered in wiring.
    row = {"id": 7, "name": "sub", "kind": "subscription", "protocol": None, "accounts": ["claude-subscription"]}
    fake = FakeAccounts(accounts={"sub": row}, models={7: ["sonnet"]}, subscriptions=[row])
    p = _ports([_profile(account="sub"), _profile("rev") | {"role": "reviewer"}], fake)
    with pytest.raises(BoardError, match="is not in account 'sub' models"):
        check_profiles(p)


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
