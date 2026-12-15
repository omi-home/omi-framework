from pathlib import Path

from helpers import make_root, run_cli, run_cli_json


def test_unknown_template_kind_is_one_line_error(tmp_path):
    code, _, err = run_cli(make_root(tmp_path), "template", "nope")
    assert code == 1
    assert len(err.strip().splitlines()) == 1


def test_unknown_add_kind_is_one_line_error(tmp_path):
    code, _, err = run_cli(make_root(tmp_path), "add", "nope", "t")
    assert code == 1
    assert len(err.strip().splitlines()) == 1


def test_failed_edit_leaves_the_item(tmp_path):
    root = make_root(tmp_path)
    run_cli(root, "add", "task", "original")
    before = run_cli_json(root, "history", "OMI-1")
    code, _, _ = run_cli(root, "edit", "OMI-1", "--status", "nope")
    assert code == 1
    assert run_cli_json(root, "show", "OMI-1")["title"] == "original"
    assert run_cli_json(root, "history", "OMI-1") == before
