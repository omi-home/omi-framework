from pathlib import Path

from helpers import make_root, run_cli, run_cli_json


def test_failed_edit_leaves_the_item(tmp_path):
    root = make_root(tmp_path)
    run_cli(root, "add", "task", "original")
    before = run_cli_json(root, "history", "OMI-1")
    code, _, _ = run_cli(root, "edit", "OMI-1", "--status", "nope")
    assert code == 1
    assert run_cli_json(root, "show", "OMI-1")["title"] == "original"
    assert run_cli_json(root, "history", "OMI-1") == before
