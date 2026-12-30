"""omi_board.accounts.domain.account_rules: the cross-field rules of an account, prices, secrets, models, order."""
import pytest

from omi_board.accounts.domain.account_rules import blank, check_account, check_prices, check_quota, clean_models, \
    clean_secret, place, secret_fields, usable_by
from omi_board.shared.domain.errors import BoardError


def test_check_account_returns_the_auth_header_to_store():
    assert check_account("subscription", None, None, None, None) is None
    assert check_account("api", "anthropic-messages", None, "https://d", None) == "bearer"
    assert check_account("api", "anthropic-messages", "x-api-key", None, None) == "x-api-key"
    assert check_account("api", "openai-chat", None, "https://x", None) is None


def test_check_account_refusals_name_the_rule():
    cases = [
        (("team", None, None, None, None), "kind 'team' must be subscription or api"),
        (("api", "anthropic-messages", "basic", "https://d", None),
         "auth_header 'basic' must be bearer or x-api-key"),
        (("api", "openai-chat", None, None, None),
         "an api account with protocol openai-chat needs a base_url"
         " (only anthropic-messages with x-api-key defaults to api.anthropic.com)"),
        (("api", "soap", None, "https://x", None),
         "protocol 'soap' must be one of anthropic-messages, openai-chat, openai-responses, google"),
    ]
    for args, message in cases:
        with pytest.raises(BoardError) as caught:
            check_account(*args)
        assert str(caught.value) == message


def test_blank_strips_and_keeps_non_strings():
    assert [blank(v) for v in ("  ", " a ", None, 3)] == [None, "a", None, 3]


def test_check_prices():
    assert check_prices(None) == {}
    assert check_prices({"input": 1, "output": None}) == {"input": 1, "output": None}
    with pytest.raises(BoardError, match="^unknown price gpu: use input, output, cache_read, cache_write$"):
        check_prices({"gpu": 1})
    for bad in (-1, True, "1"):
        with pytest.raises(BoardError, match="^price input must be a number ≥ 0$"):
            check_prices({"input": bad})


def test_clean_secret_drops_bom_and_whitespace_and_refuses_non_latin1():
    assert clean_secret("\ufefftok\r\n") == "tok"
    assert clean_secret("\ufeff\n") is None
    with pytest.raises(BoardError, match="^secret has a character that cannot go in an HTTP header$"):
        clean_secret("tok\u2028x")


def test_secret_fields_seal_the_cleaned_secret_and_keep_only_the_hint():
    sealed = []
    fields = secret_fields(" sk-abc12345\n", lambda plain: sealed.append(plain) or b"sealed")
    assert fields == {"secret": b"sealed", "secret_hint": "...2345"}
    assert sealed == ["sk-abc12345"]
    assert secret_fields("  ", lambda plain: b"never") == {"secret": None, "secret_hint": None}


def test_clean_models_drops_duplicates_and_refuses_empty():
    assert clean_models((" a", "b", "a ")) == ["a", "b"]
    with pytest.raises(BoardError, match="^a model name cannot be empty$"):
        clean_models((" ",))


def test_place_clamps_and_refuses_a_bad_priority():
    assert place(["A", "B", "C"], "C", 1) == (["C", "A", "B"], 1)
    assert place(["A", "B", "C"], "A", "9") == (["B", "C", "A"], 3)
    for bad in (0, "x", True, "²"):
        with pytest.raises(BoardError, match="priority"):
            place(["A", "B"], "A", bad)


def test_usable_by_follows_the_harness_providers():
    subscription = {"kind": "subscription", "protocol": None}
    openai = {"kind": "api", "protocol": "openai-chat"}
    assert usable_by(subscription, "claudecode") and not usable_by(subscription, "opencode")
    assert usable_by(openai, "opencode") and not usable_by(openai, "claudecode")


def test_check_quota_accepts_a_fitting_source():
    check_quota("subscription", "claude-subscription", None, None)
    check_quota("api", None, None, None)
    check_quota("subscription", None, None, None)


def test_check_quota_refusals_name_the_rule(monkeypatch):
    from omi_board.shared.domain import quota_sources
    monkeypatch.setitem(quota_sources.QUOTA_SOURCES, "x-account", {
        "label": "x", "shape": "balance", "kind": "api", "read_cost": "free", "suggest_hosts": (),
        "default_url": "{base_url}/account"})
    check_quota("api", "x-account", 5, "https://y.example/account")
    cases = [
        (("api", "nope", None, None), "unknown quota source 'nope': use claude-subscription, revid-account, huyide-key-usage, opencode-go, x-account"),
        (("api", "claude-subscription", None, None),
         "quota source 'claude-subscription' is for subscription accounts, not api"),
        (("subscription", "x-account", None, None), "quota source 'x-account' is for api accounts, not subscription"),
        (("api", "x-account", None, "http://y.example"), "quota_url must start with https://"),
        (("api", None, None, "https://y.example"), "quota_url needs a quota source"),
        (("subscription", "claude-subscription", None, "https://y.example"),
         "quota source 'claude-subscription' reads a fixed URL: no quota_url"),
        (("api", "x-account", -1, None), "min_balance must be a number ≥ 0"),
        (("api", "x-account", True, None), "min_balance must be a number ≥ 0"),
        (("api", "x-account", float("nan"), None), "min_balance must be a number ≥ 0"),
        (("api", "x-account", float("inf"), None), "min_balance must be a number ≥ 0"),
        (("api", "x-account", float("-inf"), None), "min_balance must be a number ≥ 0"),
        (("api", None, 5, None), "min_balance needs a balance quota source"),
        (("subscription", "claude-subscription", 5, None),
         "min_balance needs a balance quota source, not 'claude-subscription' (windows)"),
    ]
    for args, message in cases:
        with pytest.raises(BoardError) as caught:
            check_quota(*args)
        assert str(caught.value) == message
