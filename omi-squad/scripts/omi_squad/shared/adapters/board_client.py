"""omi-board client: every board read and write goes through `omi_board.py ... --json`, never the db file."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .settings_file import locate_plugin
from ..domain.errors import ConfigError, InfraError, SquadError

BUSY_RETRIES = 3
BUSY_WAIT_SECONDS = 2


class BoardClient:
    def __init__(self, root: Path, script: Path | None = None):
        self.root = Path(root)
        self.script = Path(script) if script else (
            locate_plugin("omi-board", self.root, "OMI_BOARD_DIR") / "scripts" / "omi_board.py")

    def _run(self, *args: str, stdin: str | None = None, timeout: float | None = None):
        """One board invocation: `omi_board.py ... --json --actor squad`, utf-8 output."""
        argv = [sys.executable, str(self.script), "--root", str(self.root), *map(str, args), "--json",
                "--actor", "squad"]
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", env=env,
                              input=stdin, timeout=timeout)

    @staticmethod
    def _message(result) -> str:
        return (result.stderr.strip().splitlines() or [f"omi-board exited {result.returncode}"])[-1]

    def call(self, *args: str, stdin: str | None = None):
        for attempt in range(BUSY_RETRIES + 1):
            result = self._run(*args, stdin=stdin)
            if result.returncode != 3:
                break
            if attempt < BUSY_RETRIES:
                time.sleep(BUSY_WAIT_SECONDS)
        message = self._message(result)
        if result.returncode == 0:
            return json.loads(result.stdout) if result.stdout.strip() else None
        if result.returncode == 1:
            raise SquadError(message)
        if result.returncode == 2:
            raise ConfigError(message)
        raise InfraError(message)

    def _live_call(self, *args: str) -> None:
        """One try, no busy retry, at most 10 seconds: a sign write must never slow the task."""
        try:
            result = self._run(*args, timeout=10)
        except subprocess.TimeoutExpired:
            raise InfraError("omi-board live: timed out after 10 seconds") from None
        if result.returncode != 0:
            raise InfraError(self._message(result))

    def live_beat(self, states: dict[str, str | tuple[str, tuple[int, int]]]) -> None:
        items = (f"{key}={state}" if isinstance(state, str)
                 else f"{key}={state[0]}:{state[1][0]}/{state[1][1]}"
                 for key, state in states.items())
        self._live_call("live", "beat", *items)

    def live_clear(self, key: str) -> None:
        self._live_call("live", "clear", key)

    def show(self, key: str) -> dict:
        data = self.call("show", key)
        if "deleted" in data:
            raise SquadError(f"unknown item {key} (deleted {data['deleted']['deleted_at'][:10]})")
        return data

    def doc(self, path: str) -> dict | None:
        """The board document of a workspace-relative spec/plan file or design folder; None when the board has none."""
        try:
            return self.call("doc", "show", path)
        except SquadError as exc:
            if str(exc).endswith(f"no document {path}"):
                return None
            raise

    def doc_sync(self) -> dict:
        """Snapshot every spec, plan and design of docs/; only a changed sha256 adds a version."""
        return self.call("doc", "sync")

    def require_approved(self, label: str, path: str) -> None:
        """Sync, then refuse a document that is not approved or changed since its approval (label: plan, design)."""
        self.doc_sync()
        doc = self.doc(path)
        if doc is None:
            hint = (": plans must live in docs/plans/ and be imported with omi_board.py import-plan"
                    if label == "plan" else "")
            raise SquadError(f"{label} {path} not found on the board{hint}")
        if doc["status"] != "approved":
            raise SquadError(f"{label} not approved: omi_board.py doc approve {path}")
        if doc["changed_since_approval"]:
            raise SquadError(f"{label} changed since approval: omi_board.py doc diff {path}, then doc approve {path}")

    def files_check(self, plan_rel: str, repo: str, task: int | None = None) -> list[dict]:
        """Findings of `files-check`: [{"task", "test", "module", "line"}] for a test missing from its task's
        Files, Run-step findings {"task", "step", "folder"} (the step runs a whole tests folder) or
        {"task", "step", "serial"} (the step runs test files serially), and {"kind": "importer"|"caller"|"path"}
        findings for a non-test importer of a deleted/moved-out module, a caller of a changed function, or a
        Modify path that is not a file,
        and {"task", "kind": "step-file", "path", "line"} findings for a file a step names that is missing from
        the task's Files (no `test` or `module` key)."""
        args = ["files-check", plan_rel, "--repo", repo]
        if task is not None:
            args += ["--task", str(task)]
        return self.call(*args)["missing"]

    def tasks_of_plan(self, plan_rel: str) -> list[dict]:
        link = {"kind": "plan", "target": plan_rel}
        return [t for t in self.call("list", "--kind", "task") if link in t["links"]]

    def move_stage(self, key: str, stage: str) -> dict:
        return self.call("move", key, "--stage", stage)

    def move_status(self, key: str, status: str) -> dict:
        return self.call("move", key, "--status", status)

    def assign(self, key: str, who: str) -> dict:
        return self.call("assign", key, who)

    def lock(self, key: str) -> list[str]:
        return self.call("lock", key)["paths"]

    def unlock(self, key: str) -> list[str]:
        return self.call("unlock", key)["paths"]

    def queue(self, action: str, key: str | None = None):
        """`queue next` returns None when the queue is empty or another item is merging."""
        try:
            return self.call("queue", action, *([key] if key else []))
        except SquadError as exc:
            if action == "next" and "merge queue empty or busy" in str(exc):
                return None
            raise

    @staticmethod
    def _flags(fields: dict) -> list[str]:
        return [x for name, value in fields.items() if value is not None
                for x in (f"--{name.replace('_', '-')}", str(value))]

    def agent_run(self, key: str, **fields) -> dict:
        """fields use the CLI flag names with '_' for '-': slot, session, input_tokens, cost, outcome, run, ..."""
        return self.call("agent-run", "add", key, *self._flags(fields))

    def agent_run_start(self, key: str, **fields) -> int:
        """Record a run as it starts (outcome running); agent_run(..., run=<id>) finishes it."""
        return self.call("agent-run", "start", key, *self._flags(fields))["run"]

    def _pick(self, *args: str) -> dict:
        try:
            return self.call("squad-config", "pick", *args)
        except SquadError as exc:
            message = str(exc).removeprefix("omi-board: ")
            if message.startswith("quota:"):
                raise SquadError(message) from None
            raise

    def pick(self, profile: str) -> dict:
        """The account a run of `profile` (forced by name) uses now, with the profile's `level`; SquadError starting
        `quota:` when none is ready."""
        return self._pick(profile)

    def pick_for(self, role: str, level: str, exclude: tuple[str, ...] = ()) -> dict:
        """The first profile of role + level that can run now, and its account, passing by the profiles in
        `exclude`; SquadError starting `quota:` when none can (the task waits: its level never changes here)."""
        return self._pick("--role", role, "--level", level, *(a for name in exclude for a in ("--exclude", name)))

    def profiles(self) -> list[dict]:
        """Every profile with its role, level and position."""
        return self.call("squad-config", "profile", "list")

    def usage(self, account: str, event_line: str) -> dict:
        """Forward a run's raw `rate_limit_event` lines (one or more); the board parses and records them and rests
        the account on a hit limit: {"limited": bool, "resets_at": str | None}."""
        return self.call("squad-config", "account", "usage", account, "--event", "-", stdin=event_line)

    def secret(self, account: str) -> str:
        """The account's secret, for the env of one docker exec only: never log, store or pass it in argv."""
        return self.call("squad-config", "account", "secret", account)["secret"]

    def finding(self, action: str, *args: str):
        return self.call("finding", action, *args)

    def files_add(self, key: str, paths: list[str], reason: str) -> list[str]:
        """Add paths to a task's Files (scope origin) with a reason; returns the paths added."""
        return self.call("files", "add", key, *paths, "--reason", reason)["added"]
