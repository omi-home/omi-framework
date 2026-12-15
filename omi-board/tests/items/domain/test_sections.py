from omi_board.items.domain.sections import missing_sections

def test_missing_sections():
    assert missing_sections("## A\n## B", "## A") == ["B"]
