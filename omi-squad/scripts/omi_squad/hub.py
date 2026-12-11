"""Hub bare repos (`.omi/squad/hub/<slug>.git`) between host repos and containers; init, next and sync.

Host repo branches only move here, and only by fast-forward (spec 6.10 "Host repo").
"""
import subprocess
import sys
from pathlib import Path

from . import docker
from .board import Board
from .shared.adapters.settings_file import locate_plugin, repo_of
from .shared.domain.errors import SquadError
from .shared.domain.squad import Squad

TASK_KINDS = ("task", "bug", "chore")   # the kinds that run as tasks; any other item (epic, feature, nfr, change) keeps its group


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace")


def hub_path(root: Path, repo: str) -> Path:
    return Path(root) / ".omi" / "squad" / "hub" / f"{repo.replace('/', '--')}.git"


def repos(sq: Squad) -> list[str]:
    return list(dict.fromkeys(repo_of(sq.root, app["path"]) for app in sq.apps))


def push_base(sq: Squad, repo: str) -> None:
    host, hub, base = sq.root / repo, hub_path(sq.root, repo), sq.base_branch
    if _git(host, "rev-parse", "--verify", "-q", f"refs/heads/{base}").returncode != 0:
        raise SquadError(f"{repo}: no '{base}' branch; create it from main first")
    if not hub.exists():
        hub.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(["git", "clone", "-q", "--bare", str(host), str(hub)], capture_output=True, text=True)
        if result.returncode != 0:
            raise SquadError(f"{repo}: cannot create the hub: {result.stderr.strip()[-200:]}")
        return
    if _git(host, "push", "-q", str(hub), f"refs/heads/{base}:refs/heads/{base}").returncode != 0:
        raise SquadError(f"{repo}: hub {base} is ahead of the host; run 'omi_squad.py sync' first")


def _check_levels(board: Board, tasks: list[dict]) -> None:
    """Every task that will still run has an engineer profile of its level, and a reviewer one of its risk's level
    when medium or high risk; the plan review (review-plan) has a reviewer of level high."""
    have = {(p["role"], p["level"]) for p in board.profiles()}
    for task in tasks:
        if task["status"] in ("done", "cancelled"):
            continue
        for role, article, level in (("engineer", "an", task["effective_level"]),
                                     ("reviewer", "a", task["risk"])):
            if (role == "engineer" or level in ("medium", "high")) and (role, level) not in have:
                raise SquadError(f"Task {task['key']} needs {article} {role} profile of level {level}: add one in "
                                 f"Settings or 'squad-config profile add ... --level {level}'")
    if ("reviewer", "high") not in have:   # review-plan always runs at level high
        raise SquadError("the plan review needs a reviewer profile of level high: add one in Settings or "
                         "'squad-config profile add ... --level high'")
    # the profiles exist; each (role, level) must also be able to run now (account enabled, secret present, quota)
    needed = {}
    for task in tasks:
        if task["status"] not in ("done", "cancelled"):
            needed.setdefault(("engineer", task["effective_level"]), task["key"])
            if task["risk"] in ("medium", "high"):
                needed.setdefault(("reviewer", task["risk"]), task["key"])
    for (role, level), key in needed.items():
        _pick_or_refuse(board, role, level, f"cannot run Task {key}")
    _pick_or_refuse(board, "reviewer", "high", "cannot run the plan review")


def _pick_or_refuse(board: Board, role: str, level: str, prefix: str) -> None:
    try:
        board.pick_for(role, level)
    except SquadError as exc:
        raise SquadError(f"{prefix}: {str(exc).removeprefix('omi-board: ')}") from None


def _check_repos(tasks: list[dict], plan_rel: str) -> None:
    """Every task names its repo: an item imported by an older board may have none, and init needs it for the hub."""
    for task in tasks:
        if not task["repo"]:
            raise SquadError(f"init: {task['key']} has no repo; run import-plan {plan_rel} --repo <repo>")


def _check_tests(board: Board, plan_rel: str, tasks: list[dict]) -> None:
    """Refuse a plan whose task modifies a module that a test uses, when the task's Files (or Unaffected) miss the test:
    the test would break and the engineer may not edit it. A done or cancelled task's findings are skipped."""
    closed = {task["plan_task_number"] for task in tasks if task["status"] in ("done", "cancelled")}   # a closed task never refuses init
    files = {task["key"]: {f["path"] for f in task["files"]}
             for task in tasks if task["status"] not in ("done", "cancelled")}
    missing = []
    for repo in dict.fromkeys(task["repo"] for task in tasks):
        mine = set().union(*(files[t["key"]] for t in tasks if t["repo"] == repo
                             and t["status"] not in ("done", "cancelled")))
        missing += [f for f in board.files_check(plan_rel, repo)
                    if f.get("module") in mine and f["task"] not in closed]
    if missing:
        raise SquadError("\n".join([f"plan {plan_rel} has tests missing from Files:", *(f["line"] for f in missing)]))


def _check_plan(sq: Squad, plan_rel: str, tasks: list[dict]) -> None:
    """Refuse (before any push) a plan creating a file outside the layout, when the
    architecture rules are on; omi-check --plan exits 1 with one line per finding.
    Plan paths are repo-relative, so each `--repo` used by the plan is passed."""
    plan = sq.root / plan_rel
    if not plan.is_file():
        return
    script = locate_plugin("omi-skills", sq.root, "OMI_SKILLS_DIR") / "scripts" / "omi-check.py"
    for repo in dict.fromkeys(t["repo"] for t in tasks if t.get("repo")):
        # A closed task never refuses init (as in _check_tests): its number is left out,
        # and a repo whose tasks are all closed is not checked at all.
        open_tasks = [t for t in tasks if t.get("repo") == repo
                      and t.get("status") not in ("done", "cancelled")]
        if not open_tasks:
            continue
        numbers = ",".join(str(t["plan_task_number"]) for t in open_tasks
                           if t.get("plan_task_number") is not None)
        argv = [sys.executable, str(script), "--root", str(sq.root), "--plan", str(plan), "--repo", repo]
        if numbers:
            argv += ["--tasks", numbers]
        result = subprocess.run(argv,
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode == 1:
            raise SquadError(result.stdout.strip() or result.stderr.strip() or "plan check failed")
        if result.returncode != 0:
            raise SquadError(f"plan check failed: {(result.stderr.strip().splitlines() or ['?'])[-1]}")


def init(sq: Squad, board: Board, plan_rel: str) -> dict:
    board.require_approved("plan", plan_rel)
    tasks = board.tasks_of_plan(plan_rel)
    _check_repos(tasks, plan_rel)   # before any push
    _check_levels(board, tasks)   # before any push
    _check_tests(board, plan_rel, tasks)   # before any push
    _check_plan(sq, plan_rel, tasks)   # before any push
    docker.ensure_daemon()
    names = repos(sq)
    for repo in names:
        push_base(sq, repo)
    from . import runs   # runs imports hub: import here, not at module level
    ready = []
    if tasks and tasks[0]["parent"]:
        feature, repo = tasks[0]["parent"], tasks[0]["repo"] or ""
        state = runs.load_state(sq.root, feature)
        if state["base_sha"] is None:   # develop when the plan started: the end-of-plan review diffs from here
            state["base_sha"] = _git(hub_path(sq.root, repo), "rev-parse", sq.base_branch).stdout.strip()
            runs.save_state(sq.root, feature, state)
    for task in tasks:
        if task["stage"] is None and task["status"] == "todo":
            board.move_stage(task["key"], "ready")
            ready.append(task["key"])
    return {"repos": names, "ready": ready}


def next_tasks(sq: Squad, board: Board) -> list[dict]:
    items = board.call("list")
    status = {i["key"]: i["status"] for i in items}
    held = {(lock["repo"] or "", lock["path"]): lock["key"] for lock in board.call("locks")}
    found = []
    for item in items:
        if item["kind"] not in TASK_KINDS or item["stage"] != "ready" or item["status"] != "todo":
            continue
        if any(status.get(dep) != "done" for dep in item["depends_on"]):
            continue
        if any(held.get((item["repo"] or "", f["path"]), item["key"]) != item["key"] for f in item["files"]):
            continue
        found.append({"key": item["key"], "title": item["title"], "level": item["effective_level"]})
    return found


def sync(sq: Squad, repo: str) -> str:
    host, hub, base = sq.root / repo, hub_path(sq.root, repo), sq.base_branch
    if _git(host, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise SquadError(f"{repo}: uncommitted changes; commit or stash them first")
    current = _git(host, "branch", "--show-current").stdout.strip()
    if current == base:
        result = _git(host, "pull", "-q", "--ff-only", str(hub), base)
    else:
        result = _git(host, "fetch", "-q", str(hub), f"refs/heads/{base}:refs/heads/{base}")
    if result.returncode != 0:
        detail = (result.stderr.strip().splitlines() or ["?"])[-1]
        raise SquadError(f"{repo}: cannot fast-forward host {base} from the hub ({detail}); "
                         f"do not edit {base} by hand while the squad runs")
    return _git(host, "rev-parse", base).stdout.strip()
