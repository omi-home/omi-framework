"""Hub bare repos (`.omi/squad/hub/<slug>.git`) between host repos and containers.

Host repo branches only move here, and only by fast-forward (spec 6.10 "Host repo")."""
import subprocess
import sys
from pathlib import Path

from ...shared.adapters.git import Git
from ...shared.adapters.settings_file import locate_plugin, repo_of
from ...shared.domain.errors import SquadError
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad


class HubRepos:
    """The hub repos of `sq`'s workspace: their names, pushing develop to the hub,
    and the plan check that refuses a plan creating a file outside the layout."""

    def __init__(self, sq: Squad):
        self.sq = sq

    def repos(self) -> list[str]:
        return list(dict.fromkeys(repo_of(self.sq.root, app["path"]) for app in self.sq.apps))

    def hub_exists(self, repo: str) -> bool:
        return Path(hub_path(self.sq, repo)).exists()

    def push_base(self, repo: str) -> None:
        sq = self.sq
        host, hub, base = Path(sq.root) / repo, Path(hub_path(sq, repo)), sq.base_branch
        if not Git().run(host, "rev-parse", "--verify", "-q", f"refs/heads/{base}", check=False):
            raise SquadError(f"{repo}: no '{base}' branch; create it from main first")
        if not hub.exists():
            hub.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(["git", "clone", "-q", "--bare", str(host), str(hub)], capture_output=True, text=True)
            if result.returncode != 0:
                raise SquadError(f"{repo}: cannot create the hub: {result.stderr.strip()[-200:]}")
            return
        try:
            Git().run(host, "push", "-q", str(hub), f"refs/heads/{base}:refs/heads/{base}")
        except SquadError:
            raise SquadError(f"{repo}: hub {base} is ahead of the host; run 'omi_squad.py sync' first") from None
        try:
            Git().run(host, "push", "-q", str(hub), "+refs/tags/*:refs/tags/*")
        except SquadError as exc:
            raise SquadError(f"{repo}: cannot push the tags to the hub: {exc}") from None

    def plan_check(self, plan_rel: str, tasks: list[dict]) -> list[str]:
        """Refuse (before any push) a plan creating a file outside the layout, when the
        architecture rules are on; omi-check --plan exits 1 with one line per finding.
        Return the warning texts of its stdout, once each over all repos.
        Plan paths are repo-relative, so each `--repo` used by the plan is passed."""
        sq = self.sq
        plan = Path(sq.root) / plan_rel
        if not plan.is_file() or not tasks:
            return []
        warnings: list[str] = []
        script = Path(locate_plugin("omi-lint", sq.root, "OMI_LINT_DIR")) / "scripts" / "omi-check.py"
        for repo in dict.fromkeys(t["repo"] for t in tasks if t.get("repo")):
            # A closed task never refuses init (as in check_tests): its number is left out,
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
            for line in result.stdout.splitlines():
                if line.startswith("warning: "):
                    text = line[len("warning: "):]
                    if text not in warnings:
                        warnings.append(text)
        return warnings
