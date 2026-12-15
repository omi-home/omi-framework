"""In-memory fakes of the agents ports, for use-case tests: scripted picks, runs and slots."""
from datetime import datetime, timezone
from pathlib import Path

from omi_squad.agents.ports import Ports
from omi_squad.pipeline.ports import Ports as PipelinePorts
from omi_squad.plan.ports import Ports as PlanPorts
from omi_squad.shared.adapters.git import Git as RealGit
from omi_squad.shared.adapters.harness import registry as harness_registry


class FakeBoard:
    """A board double: shows one item, picks a scripted profile, records every write."""

    def __init__(self, item=None, picks=(), findings=()):
        self.item = item or {"key": "OMI-2", "repo": "sandbox/api", "title": "Orders list", "body": "build it",
                             "parent": None, "effective_level": "medium", "links": [], "files": []}
        self.picks = list(picks)
        self.findings = list(findings)
        self.calls = []
        self.run_rows = []
        self.next_run = 0

    def show(self, key):
        self.calls.append(("show", key))
        if key == self.item.get("parent"):
            return {"key": key, "repo": self.item["repo"], "title": "Feature", "body": "", "parent": None,
                    "effective_level": "medium", "links": [], "files": [], "stage": "ready"}
        return dict(self.item)

    def pick(self, profile):
        self.calls.append(("pick", profile))
        return self._next(profile)

    def pick_for(self, role, level):
        self.calls.append(("pick_for", role, level))
        return self._next(role)

    def _next(self, who):
        if not self.picks:
            from omi_squad.shared.domain.errors import SquadError
            raise SquadError(f"quota: no {who} can run")
        return dict(self.picks.pop(0))

    def agent_run_start(self, key, **fields):
        self.next_run += 1
        self.run_rows.append({"key": key, **fields, "run": self.next_run, "outcome": "running"})
        return self.next_run

    def agent_run(self, key, **fields):
        self.calls.append(("agent_run", key, fields))
        for row in self.run_rows:
            if row.get("run") == fields.get("run"):
                row.update(fields)
                break
        else:
            self.run_rows.append({"key": key, **fields})
        return {}

    def assign(self, key, who):
        self.calls.append(("assign", key, who))
        return {}

    def secret(self, account):
        return f"tok-{account}"

    def usage(self, account, event_line):
        self.calls.append(("usage", account, event_line))
        return {"limited": False, "resets_at": None}

    def call(self, *args, stdin=None):
        self.calls.append(("call", args, stdin))
        return None

    def lock(self, key):
        self.calls.append(("lock", key))
        return []

    def move_stage(self, key, stage):
        self.calls.append(("move_stage", key, stage))
        return {}

    def move_status(self, key, status):
        self.calls.append(("move_status", key, status))
        return {}

    def finding(self, action, *args):
        self.calls.append(("finding", action, args))
        if action == "list":
            return list(self.findings)
        if action == "match":
            return [f for f in self.findings if f.get("status") == "open"]
        if action == "plan":
            return {}
        return {}

    def require_approved(self, label, path):
        self.calls.append(("require_approved", label, path))


class FakeContainers:
    """A containers double: every ensured container exists by name; exec_ is scripted."""

    def __init__(self, results=()):
        self.results = list(results)
        self.ensured, self.stopped, self.written, self.execs = [], [], [], []

    def ensure(self, owner, display, *, home=None, work=False, harness="claudecode", extra=()):
        name = f"{owner}-{display}"
        self.ensured.append((owner, display, home, work, harness, extra, name))
        return name

    def stop(self, name):
        self.stopped.append(name)

    def exec_(self, name, argv, *, workdir="/ws", timeout=None, check=True, env=None):
        self.execs.append((name, list(argv), workdir, timeout, check, env))
        if self.results:
            return self.results.pop(0)
        import subprocess
        return subprocess.CompletedProcess(argv, 0, "", "")

    def write_file(self, name, path, text):
        self.written.append((name, path, text))


class FakeJobs:
    def __init__(self, prepared=None, job_results=()):
        self.prepared = prepared or {"base_sha": "base", "head_sha": "head"}
        self.job_results = list(job_results)
        self.prepared_calls, self.job_calls = [], []

    def prepare_slot(self, name, repo, key):
        self.prepared_calls.append((name, repo, key))
        return dict(self.prepared)

    def job(self, name, job_name, *args):
        self.job_calls.append((name, job_name, args))
        return dict(self.job_results.pop(0)) if self.job_results else {"files": [], "ok": True}


class FakeState:
    def __init__(self, states=None):
        self.states = {k: dict(v) for k, v in (states or {}).items()}
        self.saved = []

    def load(self, key):
        base = {"attempts": 0, "engineer_session": None, "reviewer_session": None,
                "engineer_session_harness": None, "reviewer_session_harness": None, "base_sha": None,
                "gated_sha": None, "reviewed_sha": None, "recorded": []}
        return {**base, **self.states.get(key, {})}

    def save(self, key, state):
        self.states[key] = dict(state)
        self.saved.append((key, dict(state)))


class FakeHarnesses:
    """Wraps the real registry by default; tests may register scripted adapters."""

    def __init__(self, adapters=None):
        self.adapters = dict(adapters or {})

    def adapter(self, name):
        if name in self.adapters:
            return self.adapters[name]
        return harness_registry.adapter(name)


class FakeFiles:
    """In-memory filesystem: paths are strings; copy_tree records the destination."""

    def __init__(self, files=()):
        self.files = set(str(p) for p in files)
        self.copied, self.trees, self.removed = [], [], []

    def is_file(self, path):
        return str(path) in self.files

    def exists(self, path):
        return any(f == str(path) or f.startswith(str(path) + "/") for f in self.files) or str(path) in self.files

    def remove_tree(self, path):
        self.removed.append(str(path))
        self.files = {f for f in self.files if not f.startswith(str(path) + "/")}

    def copy_file(self, src, dst):
        self.copied.append((str(src), str(dst)))
        self.files.add(str(dst))

    def copy_tree(self, src, dst):
        self.trees.append((str(src), str(dst)))
        found = sorted(f for f in self.files if f == str(src) or f.startswith(str(src) + "/"))
        result = []
        for f in found:
            dest = str(dst) + f[len(str(src)):]
            if "approved" not in f.rsplit("/", 1)[-1]:
                result.append(Path(dest))
                self.files.add(dest)
        return result


class FakeSlotLock:
    def __init__(self):
        self.holders = {}

    def holder(self, slot):
        return self.holders.get(slot)

    def try_claim(self, slot, key):
        if slot in self.holders:
            return False
        self.holders[slot] = key
        return True

    def release(self, slot):
        self.holders.pop(slot, None)


class FakeClock:
    def __init__(self, moment=None):
        self.moment = moment or datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc)

    def now(self):
        return self.moment


def fake_ports(board=None, containers=None, jobs=None, state=None, harnesses=None, clock=None,
               files=None, slot_lock=None) -> Ports:
    """A Ports bundle of fakes; arguments replace the matching fake."""
    return Ports(board=board or FakeBoard(), containers=containers or FakeContainers(),
                 jobs=jobs or FakeJobs(), state=state or FakeState(),
                 harnesses=harnesses or FakeHarnesses(), clock=clock or FakeClock(),
                 files=files or FakeFiles(), slot_lock=slot_lock or FakeSlotLock())


class PlanFakeBoard:
    """A board double for plan checks: records every call."""

    def __init__(self):
        self.calls = []

    def profiles(self):
        self.calls.append(("profiles",))
        return []

    def pick_for(self, role, level):
        self.calls.append(("pick_for", role, level))
        return {"profile": f"{role}-{level}", "account": "A"}

    def files_check(self, plan_rel, repo):
        self.calls.append(("files_check", plan_rel, repo))
        return []

    def call(self, *args, **kwargs):
        self.calls.append(("call", args))
        return []

    def require_approved(self, label, path):
        self.calls.append(("require_approved", label, path))

    def tasks_of_plan(self, plan_rel):
        self.calls.append(("tasks_of_plan", plan_rel))
        return []

    def move_stage(self, key, stage):
        self.calls.append(("move_stage", key, stage))
        return {}


class PlanFakeRepos:
    def __init__(self, names=(), pushed=()):
        self.names = list(names)
        self.pushed = list(pushed)
        self.calls = []

    def repos(self):
        self.calls.append(("repos",))
        return list(self.names)

    def push_base(self, repo):
        self.calls.append(("push_base", repo))
        self.pushed.append(repo)

    def plan_check(self, plan_rel, tasks):
        self.calls.append(("plan_check", plan_rel))


class PlanFakeDaemon:
    def __init__(self):
        self.calls = 0

    def ensure_daemon(self):
        self.calls += 1


def plan_fake_ports(board=None, git=None, repos=None, state=None, containers=None) -> PlanPorts:
    """A plan Ports bundle of fakes; arguments replace the matching fake."""
    return PlanPorts(board=board or PlanFakeBoard(), git=git or RealGit(),
                     repos=repos or PlanFakeRepos(), state=state or FakeState(),
                     containers=containers or PlanFakeDaemon())


class FakeMergeLock:
    """Named locks in memory: `held` names are taken by another process."""

    def __init__(self, held=()):
        self.held = set(held)
        self.calls = []

    def lock(self, name="merge"):
        self.calls.append(("lock", name))
        if name in self.held:
            return None, False
        self.held.add(name)
        return name, True

    def unlock(self, handle):
        self.calls.append(("unlock", handle))
        self.held.discard(handle)


def pipeline_fake_ports(board=None, containers=None, jobs=None, state=None, harnesses=None,
                        merge_lock=None) -> PipelinePorts:
    """A pipeline Ports bundle of fakes; ports a test does not reach are None, so a call to one fails loudly."""
    return PipelinePorts(board=board or FakeBoard(), containers=containers or FakeContainers(),
                         jobs=jobs or FakeJobs(), state=state or FakeState(), agents=None, repos=None,
                         release_suite=None, git=None, plan=None, harnesses=harnesses or FakeHarnesses(),
                         images=None, files=None, merge_lock=merge_lock or FakeMergeLock(), parallel=None)
