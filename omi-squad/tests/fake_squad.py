"""A fake Docker for pipeline tests: container paths map to temp folders, jobs and git run for real on the host,
`claude` runs a scripted engineer or reviewer. Patches DockerContainers (exec_, write_file, stop_all) and
images.ensure_image / cli (daemon, run) and counts stop_all calls (the real one runs on the fake host)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from unittest import mock

from fake_board import SCRIPT, run_board
from fake_jobs import run_job
from fake_ports import lint_payload
from helpers import JOBS, PLUGIN, git, make_repo, make_root
from omi_squad.agents.domain.report import Outcome
from omi_squad.pipeline.use_cases import merge, run_task
from omi_squad.pipeline.use_cases.run import run
from omi_squad.plan.use_cases.init import init as plan_init
from omi_squad.entry import wiring
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker import images as docker_images
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError

REAL_STOP_ALL = DockerContainers.stop_all   # the real one runs on the fake host
FIXTURES = Path(__file__).resolve().parent / "fixtures"
IDENTITY = {"GIT_AUTHOR_NAME": "agent", "GIT_AUTHOR_EMAIL": "agent@localhost",
            "GIT_COMMITTER_NAME": "agent", "GIT_COMMITTER_EMAIL": "agent@localhost"}
VERIFY = '''import pathlib, sys
plan = pathlib.Path(sys.argv[1])
codes = plan.read_text().split() if plan.exists() else []
code = int(codes.pop(0)) if codes else 0
plan.write_text(" ".join(codes))
print("verify ran, exit", code)
sys.exit(code)
'''


def key_of(argv) -> str:
    return re.search(r"/runs/([^/\s]+)/", " ".join(argv)).group(1)


def off_now() -> str:
    """Local hours off at any hour: <yesterday>-<tomorrow> 00:00-24:00."""
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    today = datetime.now().weekday()
    return f"{days[(today - 1) % 7]}-{days[(today + 1) % 7]} 00:00-24:00"


DEFAULT_PROFILES = ("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low")


def _board(root, *argv, stdin=None):
    result = run_board(["--root", str(root), "squad-config", *argv, "--json"], stdin)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return result.stdout


def add_account(root, name, secret, *flags):
    """`squad-config account add` with the secret on stdin, as a user would. A subscription gets the models the
    default profiles use and is turned on; the first one also turns the (stored-off) default profiles on."""
    subscription = "api" not in flags
    shown = json.loads(_board(root, "show"))
    first = subscription and not any(a["kind"] == "subscription" for a in shown["accounts"])
    _board(root, "account", "add", name, *flags, "--secret", "-", stdin=secret)
    if subscription:
        _board(root, "account", "models", name, "--add", "sonnet", "--add", "opus", "--add", "haiku")
        _board(root, "account", "edit", name, "--enable")
        for p in (DEFAULT_PROFILES if first else ()):
            _board(root, "profile", "edit", p, "--enable")


def skill_line(name: str) -> str:
    """A stream-json assistant line calling the Skill tool."""
    return json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": f"t-{name}", "name": "Skill", "input": {"skill": name}}]}})


def result_json(session="s-1", ok=True, cost=0.055):
    data = json.loads((FIXTURES / "claude-ok.json").read_text(encoding="utf-8"))
    data.update(session_id=session, total_cost_usd=cost, is_error=not ok, subtype="success" if ok else "error_during")
    return json.dumps(data)


class FakeHost:
    """docker.run for container lifecycle calls: remembers which containers exist and run, and which mount a work
    volume at /ws (they share one folder, as the volume does)."""

    def __init__(self):
        self.calls, self.running, self.stopped, self.work, self.labels = [], set(), set(), {}, {}
        self.volumes = {}   # volume name -> its --label values
        self.images = {}    # image name -> its --label values
        self.socket = True   # False: the host's Docker socket cannot be mounted

    def __call__(self, argv, *, input=None, check=True, timeout=None, env=None):
        self.calls.append(list(argv))
        verb, rest, out = argv[1], argv[2:], ""
        if verb == "info":
            out = "14\n"
        elif verb == "ps":
            filters = [rest[i + 1].partition("=") for i, a in enumerate(rest) if a == "--filter"]
            wanted = {value for kind, _, value in filters if kind == "label"}
            volumes = {value for kind, _, value in filters if kind == "volume"}
            names = self.running | (self.stopped if "-a" in rest else set())
            shown = sorted(n for n in names if not wanted - self.labels.get(n, wanted)
                           and not volumes - {self.work.get(n)})
            out = "\n".join(self._row(n, rest) for n in shown)
        elif verb == "volume":
            sub = rest[0] if rest else ""
            if sub == "ls":
                wanted = {rest[i + 1].removeprefix("label=") for i, a in enumerate(rest) if a == "--filter"}
                names = sorted(n for n, labels in self.volumes.items() if not wanted - labels)
                out = "\n".join(self._volume_row(n, rest) for n in names)
            elif sub == "create":
                labels = {rest[i + 1] for i, a in enumerate(rest) if a == "--label"}
                self.volumes[rest[-1]] = labels
            elif sub == "rm":
                for name in rest[1:]:
                    self.volumes.pop(name, None)
        elif verb == "image" and rest[:1] == ["ls"]:
            wanted = {rest[i + 1].removeprefix("label=") for i, a in enumerate(rest) if a == "--filter"}
            out = "\n".join(f"{n} {n}" for n, labels in sorted(self.images.items()) if not wanted - labels)
        elif verb == "rmi":
            for name in rest:
                self.images.pop(name, None)
        elif verb == "run" and "stat" in rest:   # the quality control probe for the socket's group
            if not self.socket:
                raise InfraError("docker run: bind source path does not exist: /var/run/docker.sock")
            out = "998\n"
        elif verb == "run" and "--name" in rest:
            name = rest[rest.index("--name") + 1]
            self.running.add(name)
            self.work.update({name: a.split(":")[0] for a in rest if a.endswith(":/ws")})
            self.labels[name] = {rest[i + 1] for i, a in enumerate(rest) if a == "--label"}
        elif verb == "start":
            self.stopped.difference_update(rest)
            self.running.update(rest)
        elif verb == "stop":
            self.stopped.update(n for n in rest if n in self.running)
            self.running.difference_update(rest)
        elif verb == "rm":
            self.running.difference_update(rest)
            self.stopped.difference_update(rest)
        return subprocess.CompletedProcess(argv, 0, out, "")

    def add_container(self, name, *labels):
        """A running container somebody else than the squad under test started."""
        self.running.add(name)
        self.labels[name] = set(labels)

    @staticmethod
    def _wide(rest):
        """`--format` of the quality control listings: id and name (the fake's ids are the names), then the label."""
        shown = rest[rest.index("--format") + 1] if "--format" in rest else ""
        return shown.startswith(("{{.ID}} {{.Names}}", "{{.Name}} {{.Name}}"))

    @staticmethod
    def _wide_row(name, labels):
        squads = [label.partition("=")[2] for label in labels if label.startswith("omi.squad=")]
        return " ".join([name, name, *squads[:1]])

    def _row(self, name, rest):
        """`--format` naming `omi.task` gets the owner after the name; any other format gets the name."""
        if self._wide(rest):
            return self._wide_row(name, self.labels.get(name, ()))
        if "--format" not in rest or "omi.task" not in rest[rest.index("--format") + 1]:
            return name
        owners = [label.partition("=")[2] for label in self.labels.get(name, ()) if label.startswith("omi.task=")]
        return f"{name} {owners[0]}" if owners else name

    def _volume_row(self, name, rest):
        """`volume ls --format` naming `omi.task`: `{{.Name}} {{.Label "omi.task"}}` is name and owner;
        `-q` (or no format) is the name alone."""
        if self._wide(rest):
            return self._wide_row(name, self.volumes.get(name, ()))
        if "--format" not in rest or "omi.task" not in rest[rest.index("--format") + 1]:
            return name
        owners = [label.partition("=")[2] for label in self.volumes.get(name, ()) if label.startswith("omi.task=")]
        return f"{name} {owners[0]}" if owners else name

    def named(self, verb):
        return [c for c in self.calls if c[1] == verb]


class FakeSquad:
    """Workspace + host repo + hub + board with a plan imported (plan-two-tasks: OMI-1 feature, OMI-2, OMI-3)."""

    def __init__(self, tmp: Path, plan="plan-two-tasks.md", squad=None):
        self.tmp = Path(tmp)
        self.tmp.mkdir(parents=True, exist_ok=True)
        (self.tmp / "verify.py").write_text(VERIFY, encoding="utf-8")
        self.verify_plan = self.tmp / "verify-plan.txt"
        self.lint_plan = []   # the gate's scripted `lint` job answers, popped one per call; empty: clean; None: the real omi-lint
        self.engineer_lint_plan = []   # the same (None too) for the job at the end of an engineer's run
        verify = f'"{Path(sys.executable).as_posix()}" "{(self.tmp / "verify.py").as_posix()}" ' \
                 f'"{self.verify_plan.as_posix()}"'
        setting = {"version": 1, "skills": {"apps": [{"path": "sandbox/api", "stack": "go", "verify": [verify]}]}}
        self.root = make_root(self.tmp / "ws", setting)
        self.host = make_repo(self.root / "sandbox" / "api", {"a.go": "package a\n", "shared.go": "package a\n"})
        (self.root / "docs" / "plans").mkdir(parents=True)
        shutil.copy(FIXTURES / plan, self.root / "docs" / "plans" / "p.md")
        self.board = BoardClient(self.root, SCRIPT)
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/p.md", "--no-review", "test")
        add_account(self.root, "A", "tok-A", "--kind", "subscription")   # every run picks an account
        for name, value in (squad or {}).items():   # squad settings live on the board: {"maxAttempts": 2}
            self.board.call("squad-config", "set", re.sub(r"(?<!^)([A-Z])", r"_\1", name).lower(), value)
        self.sq = settings_file.load(self.root)
        self.calls = []          # (slot, argv) of every exec_, container paths
        self.ups, self.stop_alls, self.stop_keeps = [], [], []
        self.docker = FakeHost()
        self.agent = self.agent_writes({"a.go": "package a // done\n"})
        self.reviewer = self.reviewer_writes("No findings.")
        self.quality_control = self.quality_control_writes(lambda key, sha: "")
        self._stack = ExitStack()

    def __enter__(self):
        self._stack.enter_context(mock.patch.dict(os.environ, {
            **IDENTITY, "OMI_LINT_DIR": str(PLUGIN.parent / "omi-lint")}))
        fake_image = lambda sq, *versions, extra=(), **kwargs: \
            f"omi-agent-fake{'-' + '-'.join(extra) if extra else ''}:0"
        patches = [
            (DockerContainers, "exec_", lambda _c, slot, argv, **kw: self.exec_(slot, argv, **kw)),
            (DockerContainers, "write_file", lambda _c, slot, path, text: self.write_file(slot, path, text)),
            (DockerContainers, "stop_all", lambda _c, keep=frozenset(): self.stop_all(_c, keep)),
            (docker_cli, "ensure_daemon", lambda: None),
            (docker_cli, "run", self.docker),
            (docker_images, "image_name", fake_image),
            (docker_images, "ensure_image", lambda sq, harness=None, extra=():
             self.ups.append(extra) or f"omi-agent-fake{'-' + '-'.join(extra) if extra else ''}:0"),
        ]
        for target, name, value in patches:
            self._stack.enter_context(mock.patch.object(target, name, value))
        plan_init(wiring.plan_ports(self.sq, self.board), self.sq, "docs/plans/p.md")
        return self

    def __exit__(self, *exc):
        self._stack.close()

    def stop_all(self, containers, keep=frozenset()):
        """Patched as DockerContainers.stop_all: `containers` is the DockerContainers instance."""
        self.stop_alls.append(1)
        self.stop_keeps.append(set(keep))
        return REAL_STOP_ALL(containers, keep)

    def cname(self, stem: str) -> str:
        """The container name `DockerContainers.ensure` gives `stem` (group-display): the workspace label is appended."""
        return f"{stem}-{self.sq.label[:6]}"

    def slot_dir(self, slot) -> Path:
        return self.tmp / "slots" / self.docker.work.get(slot, slot)

    def hub(self) -> Path:
        return self.root / ".omi" / "squad" / "hub" / "sandbox--api.git"

    def host_path(self, slot, value: str) -> str:
        prefixes = {"/ws": self.slot_dir(slot), "/hub": self.root / ".omi" / "squad" / "hub",
                    "/runs": self.root / ".omi" / "squad" / "runs", "/opt/omi/jobs": JOBS}
        for prefix, target in prefixes.items():
            if value == prefix:
                return str(target)
            if value.startswith(prefix + "/"):
                return str(Path(target) / value[len(prefix) + 1:])
        return value

    def map_words(self, slot, value: str) -> str:
        """A shell command string (verify) holds container paths and python3 as words: map each word."""
        if " " not in value:
            return self.host_path(slot, value)
        words = [f'"{sys.executable}"' if w == "python3" else self.host_path(slot, w) for w in value.split(" ")]
        return " ".join(words)

    def exec_(self, slot, argv, *, workdir="/ws", timeout=None, check=True, env=None):
        self.calls.append((slot, list(argv)))
        cwd = Path(self.host_path(slot, workdir))
        cwd.mkdir(parents=True, exist_ok=True)
        if argv[0] == "claude":
            if "/opt/omi/quality-control-engineer" in argv:
                agent = self.quality_control
            elif "/opt/omi/reviewer" in argv:
                agent = self.reviewer
            else:
                agent = self.agent
            return subprocess.CompletedProcess(argv, 0, agent(slot, list(argv), cwd), "")
        if argv[0] == "opencode":
            self.agent(slot, list(argv), cwd)   # the scripted agent still writes its files; its stdout is the fixture
            return subprocess.CompletedProcess(argv, 0, (FIXTURES / "opencode-ok.jsonl").read_text(encoding="utf-8"), "")
        for i, a in enumerate(argv):
            if a.endswith("gate_job.py") and i + 1 < len(argv) and argv[i + 1] == "lint":
                plan = self.lint_plan if f"-gate-{self.sq.label[:6]}" in slot else self.engineer_lint_plan
                if plan is None:
                    break
                payload = plan.pop(0) if plan else lint_payload()
                return subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")
        for i, a in enumerate(argv):
            if a.startswith("/opt/omi/jobs/") and a.endswith(".py") and i + 1 < len(argv) and \
                    argv[i + 1] != "verify":
                mapped = [self.map_words(slot, word) for word in argv[i + 1:]]
                result = run_job(Path(a).stem, mapped)
                return subprocess.CompletedProcess(argv, result.returncode, result.stdout, result.stderr)
        if argv[0] in ("python3", "git"):
            mapped = [sys.executable if argv[0] == "python3" else "git"] + [self.map_words(slot, a) for a in argv[1:]]
            result = subprocess.run(mapped, cwd=cwd, capture_output=True, text=True)
            return subprocess.CompletedProcess(argv, result.returncode, result.stdout, result.stderr)
        return subprocess.CompletedProcess(argv, 0, "", "")   # rm of transcripts and the like: recorded only

    def write_file(self, slot, path, text):
        target = Path(self.host_path(slot, path))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def runs(self, key) -> Path:
        return self.root / ".omi" / "squad" / "runs" / key

    def agent_writes(self, files, status="DONE", rulings=(), question="", session="s-1", ok=True, also=None,
                     skills=(), proof=("none (scripted)",)):
        """files: dict, or a function key -> dict. also: a function (key, cwd) run before committing.
        skills: names of the skills the run calls (stream-json lines before the result).
        proof: one `Proof:` line of the report per entry; () writes none."""
        def agent(slot, argv, cwd):
            key = key_of(argv)
            for name, text in (files(key) if callable(files) else files).items():
                target = cwd / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            if also:
                also(key, cwd)
            if git(cwd, "status", "--porcelain"):
                git(cwd, "add", "-A")
                git(cwd, "commit", "-q", "-m", f"feat: {key}")
            report = [f"Status: {status}", "Rulings: " + ("\n".join(rulings) if rulings else "none"),
                      *(f"Proof: {line}" for line in proof)]
            if question:
                report.append(f"Question: {question}")
            if status is not None:
                (self.runs(key) / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
            return "".join(skill_line(s) + "\n" for s in skills) + result_json(
                session=session if isinstance(session, str) else session(key), ok=ok)
        return agent

    def reviewer_writes(self, *texts, session="r-1"):
        """Successive reviews write successive texts (the last one repeats)."""
        queue = list(texts)

        def reviewer(slot, argv, cwd):
            text = queue.pop(0) if len(queue) > 1 else queue[0]
            (self.runs(key_of(argv)) / "review.md").write_text(text + "\n", encoding="utf-8")
            return result_json(session=session)
        return reviewer

    def quality_control_writes(self, render):
        """A scripted quality control agent: `render(key, sha)` returns the acceptance.md body rows (or a full
        document starting with 'develop:'). It reads the hub develop sha itself, like a real agent would, and
        writes /runs/<key>/acceptance.md. Never edits repo files."""
        def agent(slot, argv, cwd):
            key = key_of(argv)
            sha = git(self.hub(), "rev-parse", "develop")
            body = render(key, sha)
            text = body if body.startswith("develop:") else f"develop: {sha}\n\n{body}"
            folder = self.runs(key)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "acceptance.md").write_text(text.rstrip() + "\n", encoding="utf-8")
            return result_json(session="qc-1")
        return agent

    def harness_argvs(self, role="engineer"):
        return [argv for _, argv in self.calls if argv[0] == "claude" and f"/opt/omi/{role}" in argv]

    def qc_argvs(self):
        return self.harness_argvs("quality-control-engineer")

    def opencode_argvs(self):
        return [argv for _, argv in self.calls if argv[0] == "opencode"]

    def push_to_develop(self, files, message="feat: elsewhere"):
        """Another change lands on hub develop (as if a task merged meanwhile)."""
        scratch = Path(tempfile.mkdtemp(prefix="scratch-", dir=self.tmp))
        subprocess.run(["git", "clone", "-q", "-b", "develop", str(self.hub()), str(scratch)], check=True)
        for name, text in files.items():
            target = scratch / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        git(scratch, "add", "-A"); git(scratch, "commit", "-q", "-m", message); git(scratch, "push", "-q")


class ReviewAgents:
    """The agents port of a reviewer that writes `review` (None: writes nothing) into the run folder."""

    def __init__(self, runs, review=None):
        self.runs, self.review, self.runs_called = runs, review, []

    def last_run(self, key, role):
        return None

    def refresh_packet(self, key):
        self.refreshed = getattr(self, "refreshed", []) + [key]

    def agent_run(self, key, **kwargs):
        self.runs_called.append(kwargs)
        if self.review is not None:
            self.runs.write(key, "review.md", self.review)
        return Outcome("ok", "")


class PipelineBase(unittest.TestCase):
    """A FakeSquad per test, with the merge poll shortened; shared by the pipeline test files, with the
    scenario setups they share."""
    plan = "plan-two-tasks.md"
    squad = None

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name), plan=self.plan, squad=self.squad).__enter__()
        self.board, self.sq = self.fake.board, self.fake.sq
        self._poll = mock.patch.object(merge, "POLL_SECONDS", 0.05)
        self._poll.start()

    def tearDown(self):
        self._poll.stop()
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def ports(self):
        """The workspace's pipeline Ports, built by the wiring as the CLI builds them."""
        return wiring.pipeline_ports(self.sq, self.board)

    def kinds(self, stops):
        return [(s.key, s.kind) for s in stops]

    def _infra_at_gate(self, key="OMI-2"):
        def broken(p, sq, key):
            p.board.move_stage(key, "gate")
            raise InfraError("slot gone")

        with mock.patch.object(run_task, "gate", broken):
            self.assertEqual(self.kinds(run(self.ports(), self.sq, [key])), [(key, "infra")])
        self.assertEqual(self.board.show(key)["stage"], "waiting")

    def _queued_at_merging(self, key="OMI-2"):
        """A published branch on the hub and a queue row left at merging, as a killed drainer left it."""
        runs_dir = self.fake.runs(key)
        runs_dir.mkdir(parents=True, exist_ok=True)
        (runs_dir / "summary.md").write_text(f"# {key} summary\n", encoding="utf-8")
        self.board.move_stage(key, "merging")
        self.board.queue("add", key)
        popped = self.board.queue("next")
        assert popped == {"key": key}, popped
        assert self.board.queue("list") == [{"position": 1, "key": key, "state": "merging"}]
        return runs_dir

    def _findings_stop(self):
        """OMI-3 stopped at review findings: it waits for main."""
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "findings")])

    def _parked_a_and_b(self):
        """OMI-2 (A) parked at the gate with a started run to resume; OMI-3 (B) parked at `waiting`, gated:
        its branch on the hub and gated_sha set, as a findings stop left it. B is built by hand, like
        `_queued_at_merging`: A and B share shared.go, so B cannot dispatch after A."""
        self._infra_at_gate("OMI-2")
        self.fake.runs("OMI-3").mkdir(parents=True, exist_ok=True)
        agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        agent("ignored", ["/runs/OMI-3/task.md", "/opt/omi/engineer"], self.fake.host)
        git(self.fake.host, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}",
            "HEAD:refs/heads/task/OMI-3")
        state = RunState(self.sq).load("OMI-3")
        state["base_sha"] = state.get("base_sha") or git(self.fake.hub(), "rev-parse", "develop")
        state["gated_sha"] = git(self.fake.host, "rev-parse", "HEAD")
        state["last_stop"] = "findings"
        RunState(self.sq).save("OMI-3", state)
        self.board.move_stage("OMI-3", "waiting")
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("still blocked\n", encoding="utf-8")
