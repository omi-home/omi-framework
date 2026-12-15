"""DocFiles adapter: snapshot/scan/exists/has_legacy_marker over workspace files."""
import pytest
from helpers import make_root

from omi_board.documents.adapters.doc_files import DocFiles

SPEC = "docs/specs/shop.md"


@pytest.fixture
def root(tmp_path):
    return make_root(tmp_path)


def write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_snapshot_spec_returns_kind_title_and_content(root):
    write(root, SPEC, "intro\n# Shop\n\nbody\n")
    assert DocFiles(root).snapshot(SPEC) == ("spec", "Shop", "intro\n# Shop\n\nbody\n")
    assert DocFiles(root).snapshot("docs/specs/gone.md") is None


def test_snapshot_crlf_and_cr_are_lf(root):
    path = write(root, SPEC, "# Shop\nbody\n")
    path.write_bytes(b"# Shop\r\nbody\r\n")
    crlf = DocFiles(root).snapshot(SPEC)
    assert "\r" not in crlf[2]
    path.write_bytes(b"# Shop\nbody\n")
    assert crlf == DocFiles(root).snapshot(SPEC)
    path.write_bytes(b"# Shop\rbody\r")
    assert DocFiles(root).snapshot(SPEC)[2] == "# Shop\nbody\n"


def test_snapshot_design_folder_skips_marker_and_binary(root):
    rel = "docs/design/orders"
    write(root, f"{rel}/a.html", "<p>hi</p>\n")
    (root / rel / "b.png").parent.mkdir(parents=True, exist_ok=True)
    (root / rel / "b.png").write_bytes(b"\x89PNG\x00\xff")
    write(root, f"{rel}/approved", "")
    snap = DocFiles(root).snapshot(rel)
    assert snap[0] == "design" and snap[1] == "orders"
    assert "--- a.html\n<p>hi</p>\n" in snap[2]
    assert "--- b.png (not stored)" in snap[2]
    assert "approved" not in snap[2]
    assert DocFiles(root).snapshot("docs/design/gone") is None


def test_snapshot_refuses_bad_paths(root):
    from omi_board.shared.domain.errors import BoardError

    for rel in ("docs/design/..", "docs/design/.", "docs//specs/a.md", "docs/specs/../plans/a.md"):
        with pytest.raises(BoardError):
            DocFiles(root).snapshot(rel)


def test_scan_finds_specs_plans_and_design_folders(root):
    write(root, SPEC, "# Shop\n")
    write(root, "docs/plans/p.md", "# P\n")
    write(root, "docs/design/orders/a.html", "A\n")
    write(root, "docs/design/orders/b.html", "B\n")
    assert DocFiles(root).scan() == ["docs/design/orders", "docs/plans/p.md", SPEC]


def test_exists_and_has_legacy_marker(root):
    files = DocFiles(root)
    assert not files.exists(SPEC, "spec")
    write(root, SPEC, "# Shop\n")
    assert files.exists(SPEC, "spec")
    assert not files.has_legacy_marker("docs/design/orders")
    write(root, "docs/design/orders/approved", "")
    assert files.has_legacy_marker("docs/design/orders")
    assert files.exists("docs/design/orders", "design")
    assert not files.exists("docs/design/orders", "spec")
