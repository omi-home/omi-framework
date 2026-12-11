"""Shared test helpers: throwaway workspace roots, git repos and an in-process CLI runner."""
import io
import json
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPTS = PLUGIN / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def make_root(tmp, setting=None):
    """A workspace root under tmp; writes `.omi/omi-setting.json` when setting is given (a str is the raw file)."""
    root = Path(tmp)
    root.mkdir(parents=True, exist_ok=True)
    if setting is not None:
        target = root / ".omi/omi-setting.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(setting if isinstance(setting, str) else json.dumps(setting), encoding="utf-8")
    return root


def git(repo, *args) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(path, files=None):
    """A git repo on branch `develop` with one commit holding `files` (default a README.md)."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "develop")
    git(path, "config", "user.name", "test")
    git(path, "config", "user.email", "test@localhost")
    git(path, "config", "commit.gpgsign", "false")
    for name, text in (files or {"README.md": "# test\n"}).items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "chore: init")
    return path


def write_acceptance(root, key, sha, rows):
    """Write runs/<key>/acceptance.md for `root`: header `develop: <sha>` plus one table row per
    (id, result, evidence, expected-vs-seen, files) tuple. Returns the path."""
    folder = Path(root) / ".omi" / "squad" / "runs" / key
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f"develop: {sha}", "", "| id | result | evidence | expected vs seen | files |",
             "|---|---|---|---|---|"]
    for row in rows:
        cells = [str(c).replace("|", "\\|") for c in row]
        lines.append("| " + " | ".join(cells) + " |")
    path = folder / "acceptance.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def enable_quality_control(board):
    """Turn on the seeded quality-control-engineer profile so a run can pick it."""
    board.call("squad-config", "profile", "edit", "quality-control-engineer", "--enable")


def run_cli(root, *args):
    """Run cli.main in-process with --root; return (exit code, stdout, stderr)."""
    from omi_squad import cli
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["--root", str(root), *args])
    return code, out.getvalue(), err.getvalue()
