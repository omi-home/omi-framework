"""omi_board.accounts.adapters.sqlite_accounts: accounts, their models, pins and history rows."""
import pytest

from helpers import make_root
from omi_board.accounts.adapters.sqlite_accounts import SqliteAccounts
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def repo(tmp_path):
    conn = open_board(make_root(tmp_path))
    r = SqliteAccounts(conn, lambda provider: "~8 input tokens per read"
                       if provider == "claude-subscription" else None)
    with transaction(conn):
        for name, kind, priority in (("B", "subscription", 2), ("A", "subscription", 1), ("ds", "api", None)):
            protocol = "anthropic-messages" if kind == "api" else None
            base_url = "https://d" if kind == "api" else None
            secret = b"sealed" if name == "A" else None
            hint = "...0000" if name == "A" else None
            prices = {"input": 1.5} if name == "ds" else {}
            source = "claude-subscription" if kind == "subscription" else None
            r.insert_account(name, kind, protocol, None, base_url, secret, hint, priority, prices, 1,
                             quota_source=source, min_balance=2.5 if name == "ds" else None)
    yield conn, r
    conn.close()


def test_account_dict_shows_the_hint_never_the_sealed_secret(repo):
    conn, r = repo
    with transaction(conn):
        r.add_model(r.account("A")["id"], "opus")
    shown = r.account_dict(r.account("A"))
    assert b"sealed" not in repr(shown).encode()
    assert (shown["secret_hint"], shown["has_secret"], shown["models"], shown["provider"], shown["read_cost"],
            shown["usage"]) == ("...0000", True, ["opus"], "claude-subscription",
                                "~8 input tokens per read", {})
    assert shown["prices"] == {k: None for k in ("input", "output", "cache_read", "cache_write")}
    ds = r.account_dict(r.account("ds"))
    assert ds["prices"]["input"] == 1.5
    assert ds["read_cost"] is None
    assert (shown["quota_source"], shown["min_balance"], shown["quota_url"]) == ("claude-subscription", None, None)
    assert (ds["quota_source"], ds["min_balance"], ds["quota_url"]) == (None, 2.5, None)


def test_order_renumber_and_remove(repo):
    conn, r = repo
    assert [a["name"] for a in r.all_accounts()] == ["A", "B", "ds"]
    with transaction(conn):
        r.renumber(["B", "A"])
    assert r.subscription_names() == ["B", "A"]
    with transaction(conn):
        r.delete_account(r.account("B")["id"])
    assert not r.exists("B") and r.exists("A")


def test_models_add_and_remove(repo):
    conn, r = repo
    account_id = r.account("ds")["id"]
    with transaction(conn):
        r.add_model(account_id, "m1")
        r.add_model(account_id, "m2")
        r.remove_model(account_id, "m1")
    assert r.models(account_id) == ["m2"]


def test_sealed_secret_and_unknown_account(repo):
    conn, r = repo
    assert bytes(r.sealed_secret("A")) == b"sealed"
    with transaction(conn):
        r.update_account(r.account("A")["id"], secret=None)
    with pytest.raises(BoardError, match="^account 'A' has no secret$"):
        r.sealed_secret("A")
    with pytest.raises(BoardError, match="^unknown account 'x'$"):
        r.account("x")


def test_pinned_by_and_log_change(repo):
    conn, r = repo
    with transaction(conn):
        conn.execute("INSERT INTO profiles(name, role, harness, model, effort, account_id, level, position)"
                     " VALUES ('p', 'engineer', 'claudecode', 'm', 'low', ?, 'low', 1)",
                     (r.account("ds")["id"],))
        r.log_change("t", "ds", "secret", "changed", "changed", always=True)
        r.log_change("t", "ds", "enabled", True, True)   # unchanged: no row
    assert r.pinned_by(r.account("ds")["id"]) == ["p"]
    events = [tuple(e) for e in conn.execute(
        "SELECT entity, name, field, old_value, new_value FROM settings_events")]
    assert events == [("account", "ds", "secret", "changed", "changed")]


def test_subscription_accounts_are_the_enabled_subscriptions_by_priority(repo):
    # Catches: subscription_accounts gaining a secret filter (it must return them all; pick filters secrets).
    conn, r = repo
    assert [a["name"] for a in r.subscription_accounts()] == ["A", "B"]   # B has no secret, still listed
    with transaction(conn):
        r.insert_account("off", "subscription", None, None, None, b"sealed", None, 3, {}, 0)
    assert [a["name"] for a in r.subscription_accounts()] == ["A", "B"]   # the off one is not enabled
