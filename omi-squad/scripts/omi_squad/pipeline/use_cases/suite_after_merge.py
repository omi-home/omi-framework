"""Run the full suite once on develop after the merges, when a run goes idle."""
import re

from ..domain.stops import Stop
from ..ports import Ports
from ...shared.domain.errors import InfraError
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad, related_of, verify_entries

_OK = re.compile(r": ok(?: \(\d+ s\))?$")


def suite_key(repo: str) -> str:
    """The lock, state and container group name of a repo's suite."""
    return f"suite-{repo.replace('/', '--')}"


def has_related(p: Ports, sq: Squad, repo: str) -> bool:
    """Whether any app of `repo` has a `related` gate, so a merged task could break an unrun test."""
    return any(related_of(app, cmd) is not None
               for app in sq.apps if p.repos.repo_of(app["path"]) == repo
               for cmd, _ in verify_entries(app))


def _failing_lines(text: str) -> str:
    """The suite's lines except the ones reporting a passed command; keep the whole text when none fail."""
    lines = [line for line in text.splitlines() if not _OK.search(line.rstrip())]
    return "\n".join(lines) or text


def _stop_detail(p: Ports, sq: Squad, repo: str, sha: str, green: str | None, text: str) -> str:
    detail = f"the full suite fails on develop:\n{text}"
    if green:
        subjects = p.git.run(hub_path(sq, repo), "log", "--format=%s", f"{green}..{sha}", check=False)
        if subjects:
            detail += "\nmerged since the last green suite: " + ", ".join(subjects.splitlines())
    return detail


def suite_after_merge(p: Ports, sq: Squad, repo: str) -> Stop | None:
    """Run the full suite on each new develop commit, and again at the end of the next run when the last result
    was red. A failed suite stops with the failing lines and the commits merged since the last green suite; an
    infra failure is not stored, so the next run tries again."""
    key = suite_key(repo)
    handle = p.merge_lock.lock_live(key)
    if handle is None:
        return None
    hub = hub_path(sq, repo)
    try:
        ran_sha, ran_text = None, ""
        while True:
            sha = p.git.run(hub, "rev-parse", f"refs/heads/{sq.base_branch}")
            state = p.state.load(key)
            if state.get("sha") == sha and state.get("ok"):
                return None
            if ran_sha == sha:
                return Stop(repo, "suite_fail",
                            _stop_detail(p, sq, repo, sha, state.get("green"), ran_text))
            try:
                p.containers.remove_group(key)
            except InfraError as exc:
                return Stop(repo, "infra", str(exc))
            error = None
            try:
                ok, suite = p.release_suite.full_suite(sq, repo, owner=key)
            except InfraError as exc:
                error = str(exc)
            finally:
                try:
                    p.containers.remove_group(key)
                except InfraError as exc:
                    p.warnings.warn(f"the suite containers were not removed: {exc}")
            if error is not None:
                return Stop(repo, "infra", error)
            text = _failing_lines(suite)
            green = sha if ok else state.get("green")
            p.state.save(key, {"sha": sha, "ok": ok, "green": green})
            ran_sha, ran_text = sha, text
    finally:
        p.merge_lock.unlock(handle)
