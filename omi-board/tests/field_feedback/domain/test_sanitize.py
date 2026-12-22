import pytest

from omi_board.field_feedback.domain.sanitize import REFUSAL, sanitize
from omi_board.shared.domain.errors import BoardError

ROOTS = ["~/.claude/plugins/cache", "E:/Orgs/omi-home/workspaces/omi-framework-workspace", "/opt/omi", "/runs/<KEY>"]


def _block(fence, lines, close=True):
    inner = "\n".join(f"line {n}" for n in range(lines))
    return f"before\n{fence}\n{inner}\n" + (f"{fence}\n" if close else "") + "after\n"


def test_each_kind_of_project_detail_is_redacted_once():
    text = ("Mail dev@example.com, see https://internal.example/x, key sk-ABCdef1234567890ABCdef1234567890,\n"
            "file E:/Github/minibox/api/x.go in Minibox.\n")
    clean, count = sanitize(text, ["minibox"], ROOTS)
    assert count == 5
    assert clean.count("[redacted]") == 5
    for leaked in ("dev@example.com", "internal.example", "sk-", "Github", "minibox", "Minibox"):
        assert leaked not in clean


def test_framework_text_is_kept():
    text = ("Path ~/.claude/plugins/cache/omi/omi-skills/1.0/skills/plan/SKILL.md and "
            "e:\\orgs\\omi-home\\workspaces\\omi-framework-workspace\\docs\\x.md and /opt/omi/skills/x.\n"
            "PR https://github.com/omi-home/omi-framework/pull/1 after /omi-skills:plan in minibox2,\n"
            "a relative path omi-board/scripts/x.py and and/or.\n")
    clean, count = sanitize(text, ["minibox"], ROOTS)
    assert (clean, count) == (text, 0)


def test_run_root_in_any_case_keeps_its_full_stop_outside():
    clean, count = sanitize("see /runs/<key>. and /runs/<KEY>.\n", [], ROOTS)
    assert (clean, count) == ("see /runs/<key>. and /runs/<KEY>.\n", 0)


def test_lookalike_repo_url_and_sibling_folder_are_redacted():
    text = ("https://github.com/omi-home/omi-framework-private and "
            "E:/Orgs/omi-home/workspaces/omi-framework-workspace-old/x.md and /opt/omi2/x\n")
    clean, count = sanitize(text, [], ROOTS)
    assert count == 3
    assert "private" not in clean and "-old" not in clean and "omi2" not in clean


def test_quoted_path_with_a_space_is_redacted_to_the_closing_quote():
    text = 'Ran "C:/Users/Jane Doe/shop/x.go" and `/home/jane doe/shop/y.go` then.\n'
    clean, count = sanitize(text, [], ROOTS)
    assert count == 2
    assert "Doe" not in clean and "doe" not in clean and "shop" not in clean
    assert clean == 'Ran "[redacted]" and `[redacted]` then.\n'


def test_other_path_forms_are_redacted():
    text = "a ~/work/app/x and \\\\host\\share\\x and /home/dev/app (see /srv/app/main.go).\n"
    clean, count = sanitize(text, [], ROOTS)
    assert count == 4
    assert clean == "a [redacted] and [redacted] and [redacted] (see [redacted]).\n"


@pytest.mark.parametrize("text", ["file:///home/jane/shop/x.go", "scp srv:/srv/shop/db.sql",
                                  "PATH=$HOME/bin:/home/jane/shop/bin"])
def test_a_path_after_a_colon_or_slash_is_redacted(text):
    clean, count = sanitize(text, [], ROOTS)
    assert count == 1
    assert "jane" not in clean and "shop" not in clean


def test_framework_text_after_a_colon_is_kept():
    text = "see:/opt/omi/skills/x and https://github.com/omi-home/omi-framework/pull/1 /omi-skills:plan a/b/c\n"
    assert sanitize(text, [], ROOTS) == (text, 0)


@pytest.mark.parametrize("text, leaks", [
    ("ssh://build-shop/home/jane/x", ("build-shop", "home", "jane")),
    ("redis://cache.shop.internal:6379/0", ("cache", "shop", "6379")),
    ("postgresql://app:pw@db.shop/orders", ("app", "pw", "db.shop", "orders")),
    ("REDIS://cache.shop/0", ("cache", "shop")),
    ("git@build-shop:team/shop.git", ("git@", "build-shop", "team", "shop")),
    ("file:///home/jane/shop/x.go", ("home", "jane", "shop")),
])
def test_a_url_of_any_scheme_is_one_redaction(text, leaks):
    clean, count = sanitize(f"see {text} now", [], ROOTS)
    assert (clean, count) == ("see [redacted] now", 1)
    assert not any(leak in clean for leak in leaks)


def test_a_redaction_is_not_matched_again():
    clean, count = sanitize("token Bearer abcdef1234567890abcdef and the word redacted", ["redacted"], ROOTS)
    assert count == 2
    assert clean == "token [redacted] and the word [redacted]"
    again, more = sanitize(clean, ["redacted"], ROOTS)
    assert (again, more) == (clean, 0)


def test_a_github_token_and_a_long_mixed_run_are_redacted():
    text = "ghp_abcdefghijklmnopqrstuvwxyz0123456789 and Ab3" + "x" * 30 + " but not omi-board-field-feedback-sanitizer-tests"
    clean, count = sanitize(text, [], ROOTS)
    assert count == 2
    assert clean == "[redacted] and [redacted] but not omi-board-field-feedback-sanitizer-tests"


def test_a_five_line_block_passes():
    for fence in ("```", "~~~"):
        assert sanitize(_block(fence, 5), [], ROOTS)[1] == 0


@pytest.mark.parametrize("text", [_block("```", 6), _block("~~~", 10), _block("```", 6, close=False),
                                  "a@b.io c@d.io e@f.io g@h.io i@j.io k@l.io"])
def test_too_much_project_detail_is_refused(text):
    with pytest.raises(BoardError) as exc:
        sanitize(text, [], ROOTS)
    assert str(exc.value) == "field-feedback: too much project detail; rewrite in framework terms"
    assert REFUSAL == str(exc.value)


@pytest.mark.parametrize("text", ["/runs/<KEY>", "see /runs/<KEY>/task.md now", "in /runs/<KEY>, and", "(/runs/<KEY>/a/b.md)."])
def test_the_run_folder_with_its_key_removed_is_kept(text):
    assert sanitize(text, [], ROOTS) == (text, 0)


def test_a_run_folder_with_a_key_is_redacted():
    assert sanitize("see /runs/OMI-12/task.md", [], ROOTS) == ("see [redacted]", 1)


def test_bearer_needs_a_long_value():
    assert sanitize("Bearer tokens are fine", [], ROOTS) == ("Bearer tokens are fine", 0)
    assert sanitize("Bearer abcdef1234567890abcdef", [], ROOTS) == ("[redacted]", 1)
