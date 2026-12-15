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

from omi_squad.shared.domain.errors import InfraError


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


HUB_LOG = ("log", "--format=%s", "develop")   # the hub develop's commit subjects, for `git(hub, *HUB_LOG)`

# stream-json capture (shape observed 2026-12-07): init, rate_limit_event, ..., result.
STREAM_LIMIT = """\
{"type": "system", "subtype": "init", "session_id": "s-9", "model": "claude-sonnet-5-5"}
{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning", "resetsAt": 4102444800, "rateLimitType": "five_hour", "unifiedWindows": {"five_hour": {"utilization": 0.99, "resetsAt": 4102444800, "status": "allowed_warning"}, "seven_day": {"utilization": 0.8, "resetsAt": 4102444800, "status": "allowed"}}}, "session_id": "s-9"}
{"type": "result", "subtype": "success", "is_error": true, "duration_ms": 2000, "num_turns": 1, "result": "You've hit your session limit · resets 3:45pm", "session_id": "s-9", "total_cost_usd": 0.001, "usage": {"input_tokens": 3, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}}
"""


class FakeDocker:
    """Records argv; `answers` maps an argv prefix (tuple) to (returncode, stdout)."""

    def __init__(self, answers=None):
        self.calls, self.inputs, self.answers = [], [], answers or {}

    def __call__(self, argv, *, input=None, check=True, timeout=None, env=None):
        self.calls.append(list(argv))
        self.inputs.append(input)
        code, out = 0, ""
        for prefix, answer in self.answers.items():
            if tuple(argv[:len(prefix)]) == prefix:
                code, out = answer
                break
        if code and check:
            raise InfraError(f"docker {argv[1]} failed")
        return subprocess.CompletedProcess(argv, code, out, "")

    def named(self, verb):
        return [c for c in self.calls if c[1:2] == [verb] or c[1:3] == verb.split()]
