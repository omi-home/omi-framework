from omi_board.findings.domain.named_paths import named_paths


def test_named_paths_needs_slash_and_extension():
    text = "fix in omi-squad/scripts/omi_squad/quality/use_cases/features_since.py and README.md"
    assert named_paths(text) == ["omi-squad/scripts/omi_squad/quality/use_cases/features_since.py"]


def test_named_paths_finds_backticked():
    assert named_paths("see `a/b/c.py`, then `d/e.go`.") == ["a/b/c.py", "d/e.go"]


def test_named_paths_ignores_line_refs_and_urls():
    assert named_paths("a/x.py L42 and https://example.com/docs/page.html") == ["a/x.py"]
