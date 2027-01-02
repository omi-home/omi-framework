"""plans.adapters.repo_files: the plan file, a repo's test files and the workspace's repos."""
import pytest
from helpers import make_check_repo, make_root, workspace

from omi_board.plans.adapters.repo_files import RepoFiles
from omi_board.shared.domain.errors import BoardError


def test_read_plan_and_its_error(tmp_path):
    (tmp_path / "p.md").write_text("# P\n", encoding="utf-8")
    files = RepoFiles(tmp_path)
    assert files.read_plan(tmp_path / "p.md") == "# P\n"
    with pytest.raises(BoardError, match=r"cannot read plan .*nope\.md: No such file or directory"):
        files.read_plan(tmp_path / "nope.md")


def test_tests_are_files_under_a_tests_folder_outside_skipped_folders(tmp_path):
    repo = make_check_repo(tmp_path)
    for rel in (".venv/tests/test_v.py", "build/tests/test_b.py", "omi-board/tests/notes.txt"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("", encoding="utf-8")
    files = RepoFiles(tmp_path, repo)
    assert files.has_repo()
    assert files.tests() == ["omi-board/tests/test_a.py", "omi-board/tests/test_b.py", "omi-board/tests/test_c.py"]
    assert files.read("omi-board/tests/test_a.py") == "from omi_board import items\n"
    assert files.read("omi-board/tests/gone.py") == ""
    assert not RepoFiles(tmp_path, tmp_path / "nope").has_repo()


def test_sources_are_the_repo_py_files_sorted_outside_skipped_folders(tmp_path):
    repo = make_check_repo(tmp_path)
    for rel in ("pkg/b.py", "pkg/a.py", ".venv/lib/x/y.py", "build/z.py",
                "node_modules/n.py", ".hidden/h.py", "pkg/notes.txt", "pkg/test_x.py"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("", encoding="utf-8")
    files = RepoFiles(tmp_path, repo)
    assert files.sources() == ["omi-board/scripts/omi_board.py",
                               "omi-board/scripts/omi_board/items.py",
                               "omi-board/tests/test_a.py", "omi-board/tests/test_b.py",
                               "omi-board/tests/test_c.py", "pkg/a.py", "pkg/b.py", "pkg/test_x.py"]


def test_workspace_repos_are_the_git_repos_of_the_apps(tmp_path):
    root = workspace(tmp_path, "a", "b/c")
    assert RepoFiles(root).workspace_repos() == ["a", "b/c"]
    assert RepoFiles(make_root(tmp_path / "bare")).workspace_repos() == []


def test_repo_name_and_is_folder(tmp_path):
    root = make_root(tmp_path)
    repo = root / "sandbox" / "shop"
    (repo / "shop" / "web").mkdir(parents=True)
    files = RepoFiles(root, repo)
    assert files.repo_name() == "sandbox/shop"
    assert files.is_folder("shop")
    assert files.is_folder("shop/web")
    assert not files.is_folder("web")
    assert not files.is_folder("shop/web/a.ts")
    assert RepoFiles(root).repo_name() == ""
    assert not RepoFiles(root, repo).is_folder("sandbox")
    assert not RepoFiles(root, repo).is_folder("sandbox/shop")   # is_folder stays relative to the repo
    assert RepoFiles(root, root).repo_name() == root.name
    assert RepoFiles(root, tmp_path.parent / "outside").repo_name() == "outside"


def test_relative_is_file_and_id_prefix(tmp_path):
    root = make_root(tmp_path, {"board": {"idPrefix": "SHOP"}})
    (root / "docs").mkdir()
    (root / "docs/s.md").write_text("", encoding="utf-8")
    files = RepoFiles(root)
    assert files.relative(root / "docs/p.md") == "docs/p.md"
    assert files.relative(tmp_path.parent / "x.md") == (tmp_path.parent / "x.md").resolve().as_posix()
    assert files.is_file("docs/s.md") and not files.is_file("docs")
    assert files.id_prefix() == "SHOP"
