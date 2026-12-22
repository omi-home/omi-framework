from omi_board.field_feedback.domain.signature import signature


def _body(command):
    return f"## What happened\n\nx\n\n## Framework\n\nomi-squad 0.13.0, {command}\n\n## Reproduce\n\n`other`\n"


def test_word_order_case_and_stop_words_do_not_matter():
    a = signature("omi-squad: the gate ignores verify paths", _body("`omi_squad.py run`"))
    b = signature("omi-squad: Verify paths are ignored by gate", _body("`omi_squad.py run`"))
    c = signature("omi-squad: gate IGNORES the verify paths [redacted]", _body("`omi_squad.py run`"))
    assert a[0] == "omi-squad" and a[1] == "omi_squad.py run"
    assert a[2] == ("gate", "ignores", "paths", "verify")
    assert a == c
    assert b[2] == ("gate", "ignored", "paths", "verify")


def test_a_different_command_gives_a_different_signature():
    title = "omi-squad: gate ignores verify paths"
    assert signature(title, _body("`omi_squad.py run`")) != signature(title, _body("`omi_squad.py fix`"))


def test_no_backticks_in_framework_gives_an_empty_command():
    assert signature("omi-board: x", _body("no command"))[1] == ""
