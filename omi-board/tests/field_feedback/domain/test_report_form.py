import pytest

from omi_board.field_feedback.domain.report_form import check_form
from omi_board.shared.domain.errors import BoardError

SECTIONS = {
    "What happened": "The gate ignored the verify paths.",
    "Expected": "The gate runs the verify paths.",
    "Framework": "omi-squad 0.13.0, `omi_squad.py run`",
    "Reproduce": "1. Run a task with verify paths.",
}


def _body(sections):
    return "".join(f"## {name}\n\n{text}\n\n" for name, text in sections.items())


def test_a_full_report_passes_with_and_without_suggested_fix():
    check_form("bug", "omi-squad: gate ignores verify paths", _body(SECTIONS))
    check_form("change", "omi-squad: gate ignores verify paths", _body({**SECTIONS, "Suggested fix": "Read them."}))


@pytest.mark.parametrize("name", list(SECTIONS))
def test_a_missing_section_is_named(name):
    sections = {k: v for k, v in SECTIONS.items() if k != name}
    with pytest.raises(BoardError, match=f"## {name}"):
        check_form("bug", "omi-squad: gate ignores verify paths", _body(sections))


def test_an_empty_section_is_named():
    with pytest.raises(BoardError, match="## Expected"):
        check_form("bug", "omi-squad: gate ignores verify paths", _body({**SECTIONS, "Expected": "  "}))


def test_kind_task_is_refused():
    with pytest.raises(BoardError, match=r"kind 'task' must be bug\|change\|idea"):
        check_form("task", "omi-squad: gate ignores verify paths", _body(SECTIONS))


@pytest.mark.parametrize("title", ["gate ignores verify paths", "omi-squad:", ": gate ignores verify paths"])
def test_a_title_without_the_plugin_form_is_refused(title):
    with pytest.raises(BoardError, match="<plugin>: <short problem>"):
        check_form("bug", title, _body(SECTIONS))


def test_an_idea_needs_only_the_title_form_and_a_nonempty_body():
    check_form("idea", "omi-board: a feedback page", "One line of text.\n")
    check_form("idea", "omi-board: a feedback page", "   \nOne line of text.\n")
    with pytest.raises(BoardError, match=r"field-feedback: the body is empty"):
        check_form("idea", "omi-board: a feedback page", "  \n")
    with pytest.raises(BoardError, match="<plugin>: <short problem>"):
        check_form("idea", "a feedback page", "One line of text.\n")
