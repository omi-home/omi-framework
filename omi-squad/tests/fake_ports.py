"""In-memory fakes of the agents ports, for use-case tests: scripted picks, runs and slots."""
from datetime import datetime, timezone
import fnmatch
from pathlib import PurePosixPath

import helpers  # noqa: F401  puts scripts/ on sys.path, so a test file run alone imports omi_squad
from omi_squad.agents.ports import Ports
from omi_squad.pipeline.ports import Ports as PipelinePorts
from omi_squad.plan.ports import Ports as PlanPorts
from omi_squad.shared.adapters.git import Git as RealGit
from omi_squad.shared.adapters.harness import registry as harness_registry


def item_with_plan(plan="docs/plans/p.md", number=2, files_check=()):
    """An item dict for a plan task: links to `plan` as its `plan_task_number`-th task, `files_check` scripted."""
    return {"key": "OMI-2", "repo": "sandbox/api", "title": "Orders list", "body": "build it",
            "parent": None, "effective_level": "medium",
            "links": [{"kind": "plan", "target": plan}], "plan_task_number": number,
            "files": [], "files_check_result": list(files_check)}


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

    def pick_for(self, role, level, exclude=()):
        self.calls.append(("pick_for", role, level, *((tuple(exclude),) if exclude else ())))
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

    def unlock(self, key):
        self.calls.append(("unlock", key))
        return []

    def move_stage(self, key, stage):
        self.calls.append(("move_stage", key, stage))
        return {}

    def move_status(self, key, status):
        self.calls.append(("move_status", key, status))
        return {}

    def files_add(self, key, paths, reason):
        self.calls.append(("files_add", key, tuple(paths), reason))
        listed = {f["path"] for f in self.item.get("files") or []}
        added = []
        for path in paths:
            if path not in listed:
                added.append(path)
                if self.item.get("files") is None:
                    self.item["files"] = []
                self.item["files"].append({"action": "modify", "path": path})
                listed.add(path)
        return {"key": key, "added": added}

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

    def files_check(self, plan_rel, repo, task=None):
        self.calls.append(("files_check", plan_rel, repo, task))
        return list(self.item.get("files_check_result", []))


class FakeContainers:
    """A containers double: every ensured container exists by name; exec_ is scripted."""

    def __init__(self, results=(), work=()):
        self.results = list(results)
        self.work = list(work)   # the containers `work_containers` finds
        self.ensured, self.started, self.stopped, self.written, self.execs = [], [], [], [], []

    def ensure(self, owner, display, *, home=None, work=False, harness="claudecode", extra=()):
        name = f"{owner}-{display}"
        self.ensured.append((owner, display, home, work, harness, extra, name))
        return name

    def work_containers(self, owner):
        return list(self.work)

    def start(self, name):
        self.started.append(name)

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
        self.prepared_calls, self.job_calls, self.kept_calls = [], [], []

    def prepare_slot(self, name, repo, key, keep_work=False):
        self.prepared_calls.append((name, repo, key))
        if keep_work:
            self.kept_calls.append((name, repo, key))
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
    """In-memory filesystem: workspace paths are strings (copy_tree records the destination); a task's run folder
    is `runs[key][name] -> text` (under `<root>/.omi/squad/runs/<key>/`), the workspace files a use case reads are `workspace[rel] -> text`."""

    def __init__(self, files=(), runs=None, workspace=None, root="ws"):
        self.root = root
        self.files = set(str(p) for p in files)
        self.runs = {k: dict(v) for k, v in (runs or {}).items()}
        self.workspace = dict(workspace or {})
        self.copied, self.trees, self.removed = [], [], []

    def is_file(self, path):
        return str(path) in self.files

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
                result.append(PurePosixPath(dest))
                self.files.add(dest)
        return result

    # A task's run folder

    def read(self, key, name):
        return self.runs.get(key, {}).get(name)

    def write(self, key, name, text):
        self.runs.setdefault(key, {})[name] = text

    def append(self, key, name, text):
        self.write(key, name, (self.read(key, name) or "") + text)

    def remove(self, key, name):
        self.runs.get(key, {}).pop(name, None)

    def exists(self, key, name):
        folder = self.runs.get(key, {})
        return name in folder or any(n.startswith(name + "/") for n in folder) or \
            any(f.startswith(f"{self.path(key, name)}/") for f in self.files)

    def names(self, key, pattern):
        """As a glob in the run folder: a pattern of one segment matches the top-level names (a folder once)."""
        depth = pattern.count("/") + 1
        found = {"/".join(n.split("/")[:depth]) for n in self.runs.get(key, {})}
        return sorted(n for n in found if fnmatch.fnmatchcase(n, pattern))

    def move(self, key, src, dst):
        self.write(key, dst, self.runs[key].pop(src))

    def path(self, key, name):
        return f"{self.root}/.omi/squad/runs/{key}/{name}"

    def read_workspace(self, rel):
        return self.workspace.get(rel)


class FakeRepos:
    """Every app is in one repo, unless `by_app` names another for its path."""

    def __init__(self, repo="sandbox/api", by_app=None):
        self.repo, self.by_app = repo, dict(by_app or {})

    def repo_of(self, app_path):
        return self.by_app.get(app_path, self.repo)


def violation(rule, path, problem="is wrong", line=None, fix="fix it"):
    """One violation as omi-lint's JSON holds it."""
    return {"rule": rule, "path": path, "line": line, "problem": problem, "fix": fix}


def lint_payload(*change, new=(), auto_scope=(), mode="block", **extra):
    """The answer of the gate's `lint` job; no argument is a clean change."""
    return {"ok": not change and not (new and mode == "block"), "new": list(new), "baselined": 0,
            "change": list(change), "auto_scope": list(auto_scope), "mode": mode, **extra}


class FakeTemplates:
    """Template texts by (role, name); an unknown one reads as `<role>/<name>`."""

    def __init__(self, texts=None):
        self.texts = dict(texts or {})

    def text(self, role, name):
        return self.texts.get((role, name), f"{role}/{name}")


class FakeSlotLock:
    def __init__(self):
        self.holders = {}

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


class FakeFeedback:
    """The framework board: records each sent block; scripted results (an exception is raised), else a new item."""

    def __init__(self, results=()):
        self.results = list(results)
        self.sent = []

    def send(self, kind, title, body):
        self.sent.append((kind, title, body))
        result = self.results.pop(0) if self.results else \
            {"key": f"OMI-{100 + len(self.sent)}", "new": True, "occurrences": 1}
        if isinstance(result, Exception):
            raise result
        return result


class FakeWarnings:
    """Records each warning's text."""

    def __init__(self):
        self.lines = []

    def warn(self, text):
        self.lines.append(text)


def fake_ports(board=None, containers=None, jobs=None, state=None, harnesses=None, clock=None,
               files=None, slot_lock=None, templates=None, feedback=None, repos=None, warnings=None) -> Ports:
    """A Ports bundle of fakes; arguments replace the matching fake. No `feedback`: no framework workspace."""
    return Ports(board=board or FakeBoard(), containers=containers or FakeContainers(),
                 jobs=jobs or FakeJobs(), state=state or FakeState(),
                 harnesses=harnesses or FakeHarnesses(), clock=clock or FakeClock(),
                 files=files or FakeFiles(), repos=repos or FakeRepos(), slot_lock=slot_lock or FakeSlotLock(),
                 templates=templates or FakeTemplates(), feedback=feedback,
                 warnings=warnings or FakeWarnings())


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

    def files_check(self, plan_rel, repo, task=None):
        self.calls.append(("files_check", plan_rel, repo, task))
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

    def hub_exists(self, repo):
        self.calls.append(("hub_exists", repo))
        return repo in self.names

    def plan_check(self, plan_rel, tasks):
        self.calls.append(("plan_check", plan_rel))
        return []


class PlanFakeDaemon:
    def __init__(self):
        self.calls = 0

    def ensure_daemon(self):
        self.calls += 1


def plan_fake_ports(board=None, git=None, repos=None, state=None, containers=None, agents=None, runs=None,
                    locks=None, images=None) -> PlanPorts:
    """A plan Ports bundle of fakes; arguments replace the matching fake. `agents`, `runs`, `locks` and `images`
    are None unless given, as for the callers that review no draft."""
    return PlanPorts(board=board or PlanFakeBoard(), git=git or RealGit(),
                     repos=repos or PlanFakeRepos(), state=state or FakeState(),
                     containers=containers or PlanFakeDaemon(), agents=agents, runs=runs, locks=locks,
                     images=images)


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

    def lock_live(self, name):
        self.calls.append(("lock_live", name))
        handle, _ = self.lock(name)
        return handle   # in memory a taken lock has no handle: the caller merges anyway

    def unlock(self, handle):
        self.calls.append(("unlock", handle))
        self.held.discard(handle)


class FakeTrees:
    """The pipeline's `files` port: records each run file or folder removed by host path."""

    def __init__(self):
        self.removed = []

    def remove(self, path):
        self.removed.append(str(path))


def pipeline_fake_ports(board=None, containers=None, jobs=None, state=None, harnesses=None,
                        merge_lock=None, runs=None, files=None, agents=None, release_suite=None,
                        warnings=None, repos=None) -> PipelinePorts:
    """A pipeline Ports bundle of fakes; ports a test does not reach are None, so a call to one fails loudly.
    `runs` is an in-memory run folder (FakeFiles) unless given."""
    return PipelinePorts(board=board or FakeBoard(), containers=containers or FakeContainers(),
                         jobs=jobs or FakeJobs(), state=state or FakeState(), agents=agents, repos=repos,
                         release_suite=release_suite, git=None, plan=None, harnesses=harnesses or FakeHarnesses(),
                         images=None, files=files, runs=runs if runs is not None else FakeFiles(),
                         merge_lock=merge_lock or FakeMergeLock(), parallel=None,
                         warnings=warnings or FakeWarnings())
