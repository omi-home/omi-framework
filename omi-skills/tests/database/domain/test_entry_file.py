import helpers  # noqa: F401

from omi_skills.database.domain.entry_file import HEADER, entry_text


def test_entry_text_starts_with_header():
    text = entry_text(["\\i a.sql"])
    assert text.startswith(HEADER)
    assert text.endswith("\n")
