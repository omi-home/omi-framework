import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.template import template
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_template_epic_is_develops_text(board):
    conn, p = board
    expected = (
        "## Goal\n\n"
        "<The outcome the features under this epic add up to.>\n\n"
        "## Features (optional)\n\n"
        "- <A feature, NFR or CR this epic groups; link them with `--parent`.>\n\n"
        "## Done when\n\n"
        "- [ ] <A check that shows the whole epic is done.>\n"
    )
    assert template(p, "epic") == expected


def test_template_bug_reads_package_file(board):
    conn, p = board
    text = template(p, "bug")
    for section in ("## Observed", "## Expected", "## Repro", "## Where"):
        assert section in text


def test_template_unknown_kind_raises(board):
    conn, p = board
    with pytest.raises(BoardError) as exc:
        template(p, "nope")
    assert "kind 'nope' must be one of" in str(exc.value)
