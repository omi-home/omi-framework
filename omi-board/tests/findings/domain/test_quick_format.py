import pytest

from omi_board.findings.domain.quick_format import parse_quick
from omi_board.shared.domain.errors import BoardError


def test_lines_and_default_file():
    got = parse_quick("- `api/x.go:L42: 🔵 nit: name too short.`\nL5-7: q: why?\nprose\n", "api/y.go")
    assert [(f["file"], f["line_start"], f["line_end"], f["severity"], f["text"]) for f in got] == \
        [("api/x.go", 42, None, "nit", "name too short."), ("api/y.go", 5, 7, "q", "why?")]
    with pytest.raises(BoardError):
        parse_quick("L5: nit: x. y.", None)


def test_range_with_repeated_l():
    # Catches: a reviewer writing `L9-L22` (seen in the first real squad run) being dropped as prose.
    got = parse_quick("internal/o.go:L9-L22: nit: map is write-only.", None)
    assert [(f["file"], f["line_start"], f["line_end"]) for f in got] == [("internal/o.go", 9, 22)]


def test_several_places():
    # Catches: `a.go:L27,L33: risk: x` dropped as prose, so an open risk merged unseen.
    got = parse_quick("a.go:L27,L33: risk: x\na.go:L11-19,L45: bug: y\na.go:L4, L9-L12: nit: z", None)
    assert [(f["line_start"], f["line_end"], f["text"]) for f in got] == \
        [(27, None, "x (also L33)"), (11, 19, "y (also L45)"), (4, None, "z (also L9-L12)")]
