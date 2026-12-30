"""Run the full suite once on develop after the merges, when a run goes idle."""
from ..domain.stops import Stop
from ..ports import Ports
from ...shared.domain.errors import InfraError
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad, related_of, verify_entries


def has_related(p: Ports, sq: Squad, repo: str) -> bool:
    """Whether any app of `repo` has a `related` gate, so a merged task could break an unrun test."""
    return any(related_of(app, cmd) is not None
               for app in sq.apps if p.repos.repo_of(app["path"]) == repo
               for cmd, _ in verify_entries(app))


def _stop_detail(p: Ports, sq: Squad, repo: str, sha: str, green: str | None, text: str) -> str:
    detail = f"the full suite fails on develop:\n{text}"
    if green:
        subjects = p.git.run(hub_path(sq, repo), "log", "--format=%s", f"{green}..{sha}")
        if subjects:
            detail += "\nmerged since the last green suite: " + ", ".join(subjects.splitlines())
    return detail


def suite_after_merge(p: Ports, sq: Squad, repo: str) -> Stop | None:
    """Run the full suite once for the current develop commit, and remember the result so later idle runs of
    this command skip it. A failed suite stops with the failing lines and the commits merged since the last
    green suite; an infra failure is not stored, so the next run tries again."""
    key = f"suite-{repo.replace('/', '--')}"
    handle = p.merge_lock.lock_live(key)
    if handle is None:
        return None
    try:
        sha = p.git.run(hub_path(sq, repo), "rev-parse", f"refs/heads/{sq.base_branch}")
        state = p.state.load(key)
        if state.get("sha") == sha:
            return None if state.get("ok") else Stop(
                repo, "suite_fail", _stop_detail(p, sq, repo, sha, state.get("green"), state["text"]))
        try:
            ok, text = p.release_suite.full_suite(sq, repo, owner="suite")
        except InfraError as exc:
            return Stop(repo, "infra", str(exc))
        finally:
            p.containers.remove_group("suite")
        green = sha if ok else state.get("green")
        p.state.save(key, {"sha": sha, "ok": ok, "text": text, "green": green})
        if ok:
            return None
        return Stop(repo, "suite_fail", _stop_detail(p, sq, repo, sha, green, text))
    finally:
        p.merge_lock.unlock(handle)
