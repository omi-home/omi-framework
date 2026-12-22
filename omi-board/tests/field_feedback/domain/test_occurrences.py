from omi_board.field_feedback.domain.occurrences import add_occurrence, count_occurrences

BODY = "## What happened\n\nx\n\n## Framework\n\nomi-board 0.17.0\n"


def test_first_line_adds_the_section_and_a_second_appends():
    once = add_occurrence(BODY, "- 2026-12-09 minibox omi-board 0.17.0")
    assert once.startswith(BODY)
    assert once.endswith("## Occurrences\n\n- 2026-12-09 minibox omi-board 0.17.0\n")
    assert count_occurrences(once) == 1
    twice = add_occurrence(once, "- 2026-12-10 a project omi-board 0.17.0")
    assert twice.startswith(BODY)
    assert twice.endswith("- 2026-12-09 minibox omi-board 0.17.0\n- 2026-12-10 a project omi-board 0.17.0\n")
    assert count_occurrences(twice) == 2


def test_the_line_goes_into_the_last_occurrences_section_before_a_later_section():
    body = "## Occurrences\n\n- one\n\n## Notes\n\nkeep\n"
    assert add_occurrence(body, "- two") == "## Occurrences\n\n- one\n- two\n\n## Notes\n\nkeep\n"
    assert count_occurrences(body) == 1
    assert count_occurrences(BODY) == 0
