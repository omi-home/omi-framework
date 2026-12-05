"""A fake Docker for pipeline tests: container paths map to temp folders, jobs run for real on the host,
`claude` runs a scripted agent. Patches omi_squad.docker.exec_ and write_file."""
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, git, make_repo, make_root
from omi_squad import config, docker, hub
from omi_squad.board import Board

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
JOBS = PLUGIN / "scripts" / "jobs"
SETTING = {"version": 1, "skills": {"apps": [{"path": "sandbox/api", "stack": "go", "verify": ["go test ./..."]}]}}
IDENTITY = {"GIT_AUTHOR_NAME": "agent", "GIT_AUTHOR_EMAIL": "agent@localhost",
            "GIT_COMMITTER_NAME": "agent", "GIT_COMMITTER_EMAIL": "agent@localhost"}


def key_of(argv) -> str:
    return re.search(r"/runs/([^/\s]+)/", " ".join(argv)).group(1)


def result_json(session="s-1", ok=True, cost=0.055):
    data = json.loads((FIXTURES / "claude-ok.json").read_text(encoding="utf-8"))
    data.update(session_id=session, total_cost_usd=cost, is_error=not ok, subtype="success" if ok else "error_during")
    return json.dumps(data)


class FakeSquad:
    """Workspace + host repo + hub + board, with a two-task plan imported (OMI-1 feature, OMI-2, OMI-3)."""

    def __init__(self, tmp: Path, setting=None, plan="plan-two-tasks.md"):
        self.tmp = Path(tmp)
        self.root = make_root(self.tmp / "ws", setting or SETTING)
        self.host = make_repo(self.root / "sandbox" / "api", {"a.go": "package a\n", "shared.go": "package a\n"})
        (self.root / "docs" / "plans").mkdir(parents=True)
        shutil.copy(FIXTURES / plan, self.root / "docs" / "plans" / "p.md")
        self.board = Board(self.root, SCRIPT)
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.sq = config.load(self.root)
        self.calls = []          # every exec_ argv, container paths
        self.agent = self.agent_writes({"a.go": "package a // done\n"})
        self._stack = ExitStack()

    # ---- context ----
    def __enter__(self):
        self._stack.enter_context(mock.patch.dict(os.environ, IDENTITY))
        self._stack.enter_context(mock.patch.object(docker, "exec_", self.exec_))
        self._stack.enter_context(mock.patch.object(docker, "write_file", self.write_file))
        self._stack.enter_context(mock.patch.object(docker, "ensure_daemon", lambda: None))
        hub.init(self.sq, self.board, "docs/plans/p.md")
        return self

    def __exit__(self, *exc):
        self._stack.close()

    # ---- path mapping ----
    def slot_dir(self, slot) -> Path:
        return self.tmp / "slots" / slot

    def host_path(self, slot, value: str) -> str:
        prefixes = {"/ws": self.slot_dir(slot), "/hub": self.root / ".omi" / "squad" / "hub",
                    "/runs": self.root / ".omi" / "squad" / "runs", "/opt/omi/jobs": JOBS}
        for prefix, target in prefixes.items():
            if value == prefix or value.startswith(prefix + "/"):
                return str(Path(target) / value[len(prefix) + 1:]) if value != prefix else str(target)
        return value

    # ---- fake docker ----
    def exec_(self, sq, slot, argv, *, workdir="/ws", timeout=None, check=True):
        self.calls.append((slot, list(argv)))
        cwd = Path(self.host_path(slot, workdir))
        cwd.mkdir(parents=True, exist_ok=True)
        if argv[0] == "claude":
            out, code = self.agent(slot, list(argv), cwd), 0
            return subprocess.CompletedProcess(argv, code, out, "")
        if argv[0] == "python3":
            mapped = [sys.executable] + [self.host_path(slot, a) for a in argv[1:]]
            result = subprocess.run(mapped, cwd=cwd, capture_output=True, text=True)
            return subprocess.CompletedProcess(argv, result.returncode, result.stdout, result.stderr)
        return subprocess.CompletedProcess(argv, 0, "", "")   # rm of transcripts and the like: recorded only

    def write_file(self, sq, slot, path, text):
        target = Path(self.host_path(slot, path))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def runs(self, key) -> Path:
        return self.root / ".omi" / "squad" / "runs" / key

    # ---- scripted agents ----
    def agent_writes(self, files, status="DONE", rulings=(), question="", session="s-1", ok=True, commit=True):
        def agent(slot, argv, cwd):
            for name, text in files.items():
                (cwd / name).write_text(text, encoding="utf-8")
            if commit and files:
                git(cwd, "add", "-A")
                git(cwd, "commit", "-q", "-m", f"feat: {key_of(argv)}")
            report = [f"Status: {status}", "Rulings: " + ("\n".join(rulings) if rulings else "none")]
            if question:
                report.append(f"Question: {question}")
            if status is not None:
                (self.runs(key_of(argv)) / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
            return result_json(session=session, ok=ok)
        return agent

    def harness_argvs(self):
        return [argv for _, argv in self.calls if argv[0] == "claude"]
