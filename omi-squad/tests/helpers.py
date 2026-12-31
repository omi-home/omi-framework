"""Shared test helpers: throwaway workspace roots, git repos and an in-process CLI runner."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPTS = PLUGIN / "scripts"
JOBS = SCRIPTS / "omi_squad" / "entry" / "jobs"   # the container jobs, copied alone into the image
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
    """Run the CLI's main in-process with --root; return (exit code, stdout, stderr)."""
    from omi_squad.entry.cli import main
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main.main(["--root", str(root), *args])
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


def job(name, *args, env=None):
    """Run a container job on the host; return (exit code, parsed JSON stdout). `verify` keeps its process."""
    argv = list(map(str, args))
    if argv[:1] == ["verify"]:
        result = subprocess.run([sys.executable, str(JOBS / f"{name}.py"), *argv], capture_output=True,
                                text=True, env={**os.environ, **(env or {})})
    else:
        from fake_jobs import run_job
        result = run_job(name, argv, env)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise AssertionError(f"{name} {args}: no JSON\nstdout: {result.stdout}\nstderr: {result.stderr}")
    return result.returncode, data


def commit(repo, files, message):
    for name, text in files.items():
        (Path(repo) / name).parent.mkdir(parents=True, exist_ok=True)
        (Path(repo) / name).write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


class JobRepos(unittest.TestCase):
    """A bare hub with develop, slot clones made by slot_job, and a gate clone for gate_job."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        host = make_repo(self.tmp / "host", {"a.txt": "a\n", "b.txt": "b\n", "go.sum": "base\n"})
        self.hub = self.tmp / "hub.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(host), str(self.hub)], check=True)
        self.develop0 = git(self.hub, "rev-parse", "develop")

    def tearDown(self):
        self._tmp.cleanup()

    def clone(self, name):
        """A slot clone (as in a container) with a git identity."""
        path = self.tmp / name
        code, data = job("slot_job", "prepare", "--repo", path, "--hub", self.hub, "--branch", f"task/{name}")
        self.assertEqual(code, 0, data)
        git(path, "config", "user.name", "eng")
        git(path, "config", "user.email", "eng@localhost")
        return path, data

    def task_commit(self, name, files):
        """A task branch on the hub with one commit changing `files`."""
        path, _ = self.clone(name)
        commit(path, files, f"feat: {name}")
        code, data = job("slot_job", "finish", "--repo", path, "--branch", f"task/{name}", "--message", "chore: x")
        self.assertEqual(code, 0, data)
        return path

    def gate(self, *args, env=None):
        gate = self.tmp / "gate"
        if not (gate / ".git").exists():
            self.assertEqual(job("slot_job", "prepare", "--repo", gate, "--hub", self.hub, "--branch",
                                 "task/gate-init")[0], 0)
            git(gate, "config", "user.name", "gate")
            git(gate, "config", "user.email", "gate@localhost")
        return job("gate_job", args[0], "--repo", gate, *args[1:], env=env)
