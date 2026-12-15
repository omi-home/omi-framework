import pytest

from omi_board.documents.domain.doc_paths import FOLDERS, kind_of, lf, norm, title_of
from omi_board.shared.domain.errors import BoardError


def test_kind_of_three_part_paths():
    assert kind_of("docs/design/users") == "design"
    assert kind_of("docs/specs/shop.md") == "spec"
    assert kind_of("docs/plans/p.md") == "plan"


def test_kind_of_file_inside_design_folder():
    assert kind_of("docs/design/users/index.html") == "design"


def test_kind_of_refuses_other_paths():
    for rel in ("README.md", "docs/other/a.md", "docs/specs/a.txt", "docs/specs/sub/a.md"):
        with pytest.raises(BoardError, match="is not a docs"):
            kind_of(rel)


def test_norm_takes_a_windows_path():
    assert norm("docs\\specs\\shop.md") == "docs/specs/shop.md"
    assert norm("docs\\design\\orders") == "docs/design/orders"
    assert kind_of(norm("docs\\design\\orders\\index.html")) == "design"


def test_norm_strips_trailing_slash_but_refuses_dot_parts():
    assert norm("docs/design/orders/") == "docs/design/orders"
    for rel in ("docs/design/..", "docs/design/.", "docs//specs/a.md", "docs/specs/../plans/a.md"):
        with pytest.raises(BoardError):
            norm(rel)


def test_title_of_drops_plan_suffix():
    assert title_of("# Shop Implementation Plan\n", "x") == "Shop"
    assert title_of("# Cart Plan\n", "x") == "Cart"
    assert title_of("intro\n# Shop\n", "x") == "Shop"
    assert title_of("no title\n", "fallback") == "fallback"


def test_lf_turns_crlf_and_cr_into_lf():
    assert lf("# Shop\r\nbody\r") == "# Shop\nbody\n"
    assert lf("clean\n") == "clean\n"


def test_folders_covers_specs_plans_and_design():
    assert FOLDERS == {"docs/specs": "spec", "docs/plans": "plan", "docs/design": "design"}
