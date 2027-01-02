"""Release of one repo (spec 6.11): version from Conventional Commits, CHANGELOG, PR develop -> main.

A repo with `.claude-plugin/marketplace.json` releases per plugin: each changed plugin folder gets its own
version, CHANGELOG and tag `<name>-v<ver>` (the plugin that kept plain `v*` tags keeps them), in one PR.
The user merges the PR on GitHub; `finish` then tags main. Runs only when no task is in flight.
"""
import functools

from .full_suite import full_suite
from ..domain.changelog import _prepend, changelog
from ..domain.versions import next_version
from ..ports import Ports
from ...plan.domain.draft_request import LABEL
from ...shared.domain.errors import InfraError, SquadError
from ...shared.domain.kinds import is_group, owner_of
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad

ACTIVE = ("running", "fixing", "gate", "review", "merging")


def _start_plugins(p: Ports, sq: Squad, repo: str, units: list[dict]) -> dict:
    host, base = sq.root / repo, sq.base_branch
    changed = []
    for unit in units:
        subjects, bodies = p.units.commits(host, unit["last"], unit["folder"])
        if subjects:
            changed.append((unit, subjects, bodies))
    if not changed:
        raise SquadError(f"{repo}: nothing to release")
    rows = p.quality.require_accepted(repo, p.git.run(host, "rev-parse", "HEAD"))

    # folder -> features whose done tasks touch it (the board list is read once for every unit).
    folder_features: dict[str, set[str]] = {}
    items = p.board.call("list", "--repo", repo)
    by_key = {i["key"]: i for i in items}
    for item in items:
        if not is_group(item) and item.get("kind") in ("task", "bug", "chore") and item.get("status") == "done":
            owner = owner_of(item, by_key)
            if not owner:
                continue
            for f in item.get("files", []):
                path = f["path"] if isinstance(f, dict) else str(f)
                for unit in units:
                    folder = unit["folder"]
                    if path == folder or path.startswith(folder + "/"):
                        folder_features.setdefault(folder, set()).add(owner)
    claimed = set().union(*folder_features.values()) if folder_features else set()
    # Rows no unit claims (no done task under a unit folder): disclose them in every changed unit,
    # never silently drop the accepted CANNOT_CHECK disclosure from the release.
    unclaimed = [r for r in rows if r.get("feature") not in claimed]

    def unit_rows(unit):
        features = folder_features.get(unit["folder"], set())
        return [r for r in rows if r.get("feature") in features] + unclaimed

    ok, suite = full_suite(p, sq, repo)
    if not ok:
        raise SquadError(f"{repo}: full suite failed, nothing released: {'; '.join(suite.splitlines())}")
    date, released, notes, paths = p.clock.today(), [], [], []
    for unit, subjects, bodies in changed:
        version = next_version(unit["base"], subjects, bodies).lstrip("v")
        text = changelog(version, subjects, date)
        suffix = "\n".join(p.quality.not_verified(unit_rows(unit)))
        if suffix:
            text += "\n### Not verified\n\n" + suffix + "\n"
        folder = unit["folder"]
        log = host / folder / "CHANGELOG.md"
        p.files.write(log, _prepend(text, p.files.read(log)))
        p.files.set_version(host / folder / ".claude-plugin" / "plugin.json", version)
        paths += [f"{folder}/CHANGELOG.md", f"{folder}/.claude-plugin/plugin.json"]
        notes.append(f"# {unit['name']}\n\n{text}")
        released.append({"name": unit["name"], "version": version, "tag": f"{unit['prefix']}{version}"})
    names = [f"{u['name']} {u['version']}" for u in released]
    p.git.run(host, "add", *paths)
    p.git.run(host, "commit", "-q", "-m", f"chore(release): {', '.join(names)}")
    p.git.run(host, "push", "-q", str(hub_path(sq, repo)), f"{base}:{base}")
    p.git.run(host, "push", "-q", "origin", base)
    url = p.git.gh(host, "pr", "create", "--base", "main", "--head", base, "--title", f"release {' + '.join(names)}",
                   "--body", "\n".join(notes) + f"\n## Full suite\n\n{suite}\n")
    pr = int(url.rstrip("/").rsplit("/", 1)[-1])
    milestones = {m["name"] for m in p.board.call("milestone", "list")}
    for name in names:
        if name not in milestones:
            p.board.call("milestone", "add", name)
    p.files.save_pending(repo, {"units": released, "pr": pr})
    return {"units": released, "pr": pr}


def removes_release_group(fn):
    """Remove the `release` group afterwards: it belongs to no task, so nothing waits on it.
    A failed removal is reported, not raised: it must not hide the result or the error of `fn`."""
    @functools.wraps(fn)
    def wrapper(p, sq, *args, **kwargs):
        try:
            return fn(p, sq, *args, **kwargs)
        finally:
            try:
                p.containers.remove_group("release")
            except InfraError as exc:
                p.warnings.warn(f"the release containers were not removed: {exc}")
    return wrapper


@removes_release_group
def start(p: Ports, sq: Squad, repo: str) -> dict:
    items = [i for i in p.board.call("list") if LABEL not in i.get("labels", [])]
    busy = [i["key"] for i in items if i["stage"] in ACTIVE]
    if busy:
        raise SquadError(f"tasks still in flight: {', '.join(busy)}; release when they stop")
    waiting = [i["key"] for i in items if i["stage"] == "waiting"]
    if waiting:
        raise SquadError(f"tasks waiting for main: {', '.join(waiting)}; fix, merge or drop them, then release")
    host, base = sq.root / repo, sq.base_branch
    p.plan.sync(repo)
    if p.git.run(host, "branch", "--show-current") != base:
        raise SquadError(f"{repo}: check out '{base}' first")
    p.containers.remove_group("release")   # a stale group of a release killed before its finally goes first
    units = p.units.plugins(host)
    if units is not None:
        return _start_plugins(p, sq, repo, units)
    last = p.units.last_tag(host, "v*")
    subjects, bodies = p.units.commits(host, last)
    if not subjects:
        raise SquadError(f"{repo}: nothing to release")
    rows = p.quality.require_accepted(repo, p.git.run(host, "rev-parse", "HEAD"))
    ok, suite = full_suite(p, sq, repo)
    if not ok:
        raise SquadError(f"{repo}: full suite failed, nothing released: {'; '.join(suite.splitlines())}")
    version = next_version(last, subjects, bodies)
    notes = changelog(version, subjects, p.clock.today())
    extra = p.quality.not_verified(rows)
    if extra:
        notes += "\n### Not verified\n\n" + "\n".join(extra) + "\n"
    log = host / "CHANGELOG.md"
    p.files.write(log, _prepend(notes, p.files.read(log)))
    package = host / "package.json"
    if p.files.exists(package):
        p.files.set_version(package, version.lstrip("v"))
    p.git.run(host, "add", "CHANGELOG.md", *(["package.json"] if p.files.exists(package) else []))
    p.git.run(host, "commit", "-q", "-m", f"chore(release): {version}")
    p.git.run(host, "push", "-q", str(hub_path(sq, repo)), f"{base}:{base}")
    p.git.run(host, "push", "-q", "origin", base)
    url = p.git.gh(host, "pr", "create", "--base", "main", "--head", base, "--title", f"release {version}",
                   "--body", f"{notes}\n## Full suite\n\n{suite}\n")
    pr = int(url.rstrip("/").rsplit("/", 1)[-1])
    p.board.call("milestone", "add", version)
    for item in p.board.call("list", "--status", "done", "--repo", repo):
        if item["milestone"] is None:
            p.board.call("edit", item["key"], "--milestone", version)
    p.files.save_pending(repo, {"version": version, "pr": pr})
    return {"version": version, "pr": pr}
