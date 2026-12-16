"""Shared test helpers: throwaway workspace roots and an in-process CLI runner."""
import io
import json
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPTS = PLUGIN / "scripts"
SCRIPT = SCRIPTS / "omi_board.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def make_root(tmp, setting=None):
    """A workspace root under tmp; writes `.omi/omi-setting.json` when setting is given (a str is the raw file)."""
    root = Path(tmp)
    root.mkdir(parents=True, exist_ok=True)
    if setting is not None:
        target = root / ".omi/omi-setting.json"
        target.parent.mkdir(exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="") as f:
            f.write(setting if isinstance(setting, str) else json.dumps(setting))
    return root


def workspace(tmp, *repos):
    """A workspace root whose `skills.apps` are the given folders, each a git repo."""
    for repo in repos:
        (Path(tmp) / repo).mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(Path(tmp) / repo)], check=True)
    return make_root(tmp, {"skills": {"apps": [{"path": repo} for repo in repos]}})


CHECK_MODULE = "omi-board/scripts/omi_board/items.py"
CHECK_PLAN = """# P Plan

### Task 1: A

**Files:**
- Modify: `omi-board/scripts/omi_board/items.py`
- Create: `omi-board/scripts/omi_board/new.py`
- Test: `omi-board/tests/test_a.py`
- Unaffected: `omi-board/tests/test_b.py` (fixtures only)
"""


def make_check_repo(tmp):
    """Repo `tmp/r` for CHECK_PLAN: test_a is in Files, test_b Unaffected, test_c uses the module but is missing."""
    repo = Path(tmp) / "r"
    for rel, text in {"omi-board/tests/test_a.py": "from omi_board import items\n",
                      "omi-board/tests/test_b.py": "from omi_board import items\n",
                      "omi-board/tests/test_c.py": "from omi_board.items import x\n",
                      "omi-board/scripts/omi_board/items.py": "",
                      "omi-board/scripts/omi_board.py": ""}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    return repo


def run_cli(root, *args):
    """Run entry.cli.main.main in-process with --root; return (exit code, stdout, stderr)."""
    from omi_board.entry.cli.main import main
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(["--root", str(root), *args])
    return code, out.getvalue(), err.getvalue()


def make_plan_repo(root, plan_rel, plan_text):
    """A tiny repo under `root/r` (two tests use the module, one listed, one not) plus the plan file at `root/<plan_rel>`; returns the repo dir."""
    repo = Path(root) / "r"
    for rel, text in {"omi-board/tests/test_a.py": "from omi_board import items\n",
                      "omi-board/tests/test_c.py": "from omi_board.items import x\n",
                      "omi-board/scripts/omi_board/items.py": ""}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    (Path(root) / plan_rel).parent.mkdir(parents=True, exist_ok=True)
    (Path(root) / plan_rel).write_text(plan_text, encoding="utf-8")
    return repo


def run_cli_json(root, *args):
    """Parsed stdout of run_cli(..., "--json"); fails loudly on a non-zero exit."""
    code, out, err = run_cli(root, *args, "--json")
    if code != 0:
        raise AssertionError(f"exit {code}: {err}")
    return json.loads(out)
