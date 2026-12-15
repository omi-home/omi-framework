from omi_board.items.domain import sections


def test_missing_sections():
    assert sections.missing_sections("## A\n## B", "## A") == ["B"]


def test_missing_sections_optional_may_go():
    assert sections.missing_sections("## A\n## B (optional)", "## A") == []
    assert sections.missing_sections("## A\n## B (optional)", "## A\n## B") == []


def test_epic_template_line_is_byte_exact():
    expected_line = "- <A feature, NFR or CR this epic groups; link them with `--parent`.>"
    assert expected_line in sections._EPIC_TEMPLATE.splitlines()
    assert "--parent`>." not in sections._EPIC_TEMPLATE
