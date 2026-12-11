"""Release of one repo (spec 6.11): version from Conventional Commits, CHANGELOG, PR develop -> main.

A repo with `.claude-plugin/marketplace.json` releases per plugin: each changed plugin folder gets its own
version, CHANGELOG and tag `<name>-v<ver>` (the plugin that kept plain `v*` tags keeps them), in one PR.

The user merges the PR on GitHub; `finish` then tags main, syncs develop, closes the milestone.
Only this module runs `gh`, and only on the host. Runs only when no task is in flight.
"""
import json
import re
import functools
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import docker, hub, runs
from .board import Board
from .shared.adapters.settings_file import repo_of
from .shared.domain.errors import InfraError, SquadError
from .shared.domain.squad import Squad, verify_entries

ACTIVE = ("running", "fixing", "gate", "review", "merging")
TYPE = re.compile(r"^(\w+)(\([^)]*\))?(!)?:\s*(.*)$")


def run_git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
                            errors="replace")
    if result.returncode != 0:
        last = (result.stderr.strip().splitlines() or [f"exit {result.returncode}"])[-1]
        raise SquadError(f"git {args[0]}: {last}")
    return result.stdout.strip()


def run_gh(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    except FileNotFoundError:
        raise InfraError("gh not found: install the GitHub CLI and run 'gh auth login'") from None
    if result.returncode != 0:
        raise InfraError(f"gh {args[0]} {args[1]}: {(result.stderr.strip().splitlines() or ['failed'])[-1]}")
    return result.stdout.strip()


def next_version(last_tag: str | None, subjects: list[str], bodies: list[str]) -> str:
    major, minor, patch = map(int, (last_tag or "v0.0.0").lstrip("v").split("."))
    parsed = [TYPE.match(s) for s in subjects]
    if any(m and m.group(3) for m in parsed) or any("BREAKING CHANGE" in b for b in bodies):
        return f"v{major + 1}.0.0"
    if any(m and m.group(1) == "feat" for m in parsed):
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{patch + 1}"


def changelog(version: str, subjects: list[str], date: str) -> str:
    groups = {"Features": [], "Fixes": [], "Other": []}
    for subject in subjects:
        m = TYPE.match(subject)
        kind, text = (m.group(1), m.group(4)) if m else ("other", subject)
        if kind == "chore" and m.group(2) == "(release)":
            continue   # earlier release commits
        groups["Features" if kind == "feat" else "Fixes" if kind == "fix" else "Other"].append(text)
    out = [f"## {version} ({date})", ""]
    for title, entries in groups.items():
        if entries:
            out += [f"### {title}", "", *[f"- {e}" for e in entries], ""]
    return "\n".join(out)


def _pending(sq: Squad, repo: str) -> Path:
    return sq.root / ".omi" / "squad" / f"release-{repo.replace('/', '--')}.json"


def full_suite(sq: Squad, repo: str, owner: str = "release") -> tuple[bool, str]:
    """Every app's verify on hub develop, in `owner`'s gate container (the caller removes the owner's group)."""
    docker.ensure_image(sq)
    name = docker.ensure(sq, owner, "gate", home=None, work=False)
    for host, target in ((sq.root / ".omi" / "omi-setting.json", "/ws/.omi/omi-setting.json"),):
        docker.write_file(sq, name, target, host.read_text(encoding="utf-8"))
    runs.job(sq, name, "slot_job", "prepare", "--repo", f"/ws/{repo}", "--hub",
             f"/hub/{hub.hub_path(sq.root, repo).name}", "--branch", sq.base_branch, "--base", sq.base_branch)
    lines, ok = [], True
    commands = [(app, cmd) for app in sq.apps if repo_of(sq.root, app["path"]) == repo
                for cmd, _ in verify_entries(app)]
    for i, (app, cmd) in enumerate(commands, start=1):   # one log per command, named as pipeline.gate names its logs
        log = f"{owner}-{repo.replace('/', '--')}-{i}.log"
        done = runs.job(sq, name, "gate_job", "verify", "--cwd", f"/ws/{app['path']}",
                        "--log", f"/runs/{log}", "--", cmd)
        ok &= done["ok"]
        lines.append(f"{cmd}: ok" if done["ok"] else f"{cmd}: FAIL exit {done['exit']} (full log /runs/{log})")
    return ok, "\n".join(lines) or "(no verify commands)"


def _commits(host: Path, since: str | None, folder: str | None = None) -> tuple[list[str], list[str]]:
    log = run_git(host, "log", "--format=%s%x1f%b%x1e", *([f"{since}..HEAD"] if since else []),
                  *(["--", folder] if folder else []))
    pairs = [entry.strip().split("\x1f", 1) for entry in log.split("\x1e") if entry.strip()]
    return [p[0] for p in pairs], [p[1] if len(p) > 1 else "" for p in pairs]


def _last_tag(host: Path, pattern: str) -> str | None:
    describe = subprocess.run(["git", "-C", str(host), "describe", "--tags", "--abbrev=0", "--match", pattern],
                              capture_output=True, text=True)
    return describe.stdout.strip() if describe.returncode == 0 else None


def _semver(text: str | None) -> tuple[int, int, int]:
    try:
        major, minor, patch = (int(part) for part in str(text or "0.0.0").lstrip("v").split("."))
    except ValueError:
        return (0, 0, 0)
    return (major, minor, patch)


def _plugins(host: Path) -> list[dict] | None:
    """Plugin units of a marketplace repo, or None for a single-repo release (no marketplace, or no unit).

    Each unit: name, folder, last tag, tag prefix, base version (the higher of the last tag's version and
    plugin.json's). The plain `v*` tags belong to the untagged unit whose plugin.json version equals the
    latest `v*` tag or is nearest ahead of it; no unit takes them when two are equally near.
    """
    market = host / ".claude-plugin" / "marketplace.json"
    if not market.exists():
        return None
    units = []
    for plugin in json.loads(market.read_text(encoding="utf-8")).get("plugins", []):
        folder = str(plugin.get("source", "")).removeprefix("./").rstrip("/")
        manifest = host / folder / ".claude-plugin" / "plugin.json"
        if not folder or not manifest.is_file():
            continue
        name = plugin["name"]
        current = _semver(json.loads(manifest.read_text(encoding="utf-8")).get("version"))
        units.append({"name": name, "folder": folder, "last": _last_tag(host, f"{name}-v*"), "prefix": f"{name}-v",
                      "current": current})
    if not units:
        return None
    plain = _last_tag(host, "v*")
    if plain:
        candidates = sorted((u["current"], i) for i, u in enumerate(units)
                            if u["last"] is None and u["current"] >= _semver(plain))
        if candidates and (len(candidates) == 1 or candidates[0][0] != candidates[1][0]):
            owner = units[candidates[0][1]]
            owner["last"], owner["prefix"] = plain, "v"
    for unit in units:
        tagged = _semver(unit["last"][len(unit["prefix"]):]) if unit["last"] else (0, 0, 0)
        unit["base"] = "v%d.%d.%d" % max(tagged, unit.pop("current"))
    return units


def _prepend(path: Path, notes: str) -> None:
    path.write_text(notes + "\n" + (path.read_text(encoding="utf-8") if path.exists() else ""),
                    encoding="utf-8", newline="\n")


def _set_version(path: Path, version: str) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = version
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def _start_plugins(sq: Squad, board: Board, repo: str, units: list[dict]) -> dict:
    host, base = sq.root / repo, sq.base_branch
    changed = []
    for unit in units:
        subjects, bodies = _commits(host, unit["last"], unit["folder"])
        if subjects:
            changed.append((unit, subjects, bodies))
    if not changed:
        raise SquadError(f"{repo}: nothing to release")
    from .quality import not_verified, require_accepted
    rows = require_accepted(sq, repo, run_git(host, "rev-parse", "HEAD"))

    # folder -> features whose done tasks touch it (the board list is read once for every unit).
    folder_features: dict[str, set[str]] = {}
    for item in board.call("list", "--repo", repo):
        if item.get("kind") in ("task", "bug", "chore") and item.get("status") == "done" and item.get("parent"):
            for f in item.get("files", []):
                path = f["path"] if isinstance(f, dict) else str(f)
                for unit in units:
                    folder = unit["folder"]
                    if path == folder or path.startswith(folder + "/"):
                        folder_features.setdefault(folder, set()).add(item["parent"])
    claimed = set().union(*folder_features.values()) if folder_features else set()
    # Rows no unit claims (no done task under a unit folder): disclose them in every changed unit,
    # never silently drop the accepted CANNOT_CHECK disclosure from the release.
    unclaimed = [r for r in rows if r.get("feature") not in claimed]

    def unit_rows(unit):
        features = folder_features.get(unit["folder"], set())
        return [r for r in rows if r.get("feature") in features] + unclaimed

    ok, suite = full_suite(sq, repo)
    if not ok:
        raise SquadError(f"{repo}: full suite failed, nothing released: {'; '.join(suite.splitlines())}")
    date, released, notes, paths = datetime.now(timezone.utc).strftime("%Y-%m-%d"), [], [], []
    for unit, subjects, bodies in changed:
        version = next_version(unit["base"], subjects, bodies).lstrip("v")
        text = changelog(version, subjects, date)
        suffix = "\n".join(not_verified(unit_rows(unit)))
        if suffix:
            text += "\n### Not verified\n\n" + suffix + "\n"
        folder = unit["folder"]
        _prepend(host / folder / "CHANGELOG.md", text)
        _set_version(host / folder / ".claude-plugin" / "plugin.json", version)
        paths += [f"{folder}/CHANGELOG.md", f"{folder}/.claude-plugin/plugin.json"]
        notes.append(f"# {unit['name']}\n\n{text}")
        released.append({"name": unit["name"], "version": version, "tag": f"{unit['prefix']}{version}"})
    names = [f"{u['name']} {u['version']}" for u in released]
    run_git(host, "add", *paths)
    run_git(host, "commit", "-q", "-m", f"chore(release): {', '.join(names)}")
    run_git(host, "push", "-q", str(hub.hub_path(sq.root, repo)), f"{base}:{base}")
    run_git(host, "push", "-q", "origin", base)
    url = run_gh(host, "pr", "create", "--base", "main", "--head", base, "--title", f"release {' + '.join(names)}",
                 "--body", "\n".join(notes) + f"\n## Full suite\n\n{suite}\n")
    pr = int(url.rstrip("/").rsplit("/", 1)[-1])
    milestones = {m["name"] for m in board.call("milestone", "list")}
    for name in names:
        if name not in milestones:
            board.call("milestone", "add", name)
    _pending(sq, repo).write_text(json.dumps({"units": released, "pr": pr}), encoding="utf-8")
    return {"units": released, "pr": pr}


def _removes_release_group(fn):
    """Remove the `release` group afterwards: it belongs to no task, so nothing waits on it."""
    @functools.wraps(fn)
    def wrapper(sq, *args, **kwargs):
        try:
            return fn(sq, *args, **kwargs)
        finally:
            docker.remove_group(sq, "release")
    return wrapper


@_removes_release_group
def start(sq: Squad, board: Board, repo: str) -> dict:
    items = board.call("list")
    busy = [i["key"] for i in items if i["stage"] in ACTIVE]
    if busy:
        raise SquadError(f"tasks still in flight: {', '.join(busy)}; release when they stop")
    waiting = [i["key"] for i in items if i["stage"] == "waiting"]
    if waiting:
        raise SquadError(f"tasks waiting for main: {', '.join(waiting)}; fix, merge or drop them, then release")
    host, base = sq.root / repo, sq.base_branch
    hub.sync(sq, repo)
    if run_git(host, "branch", "--show-current") != base:
        raise SquadError(f"{repo}: check out '{base}' first")
    docker.remove_group(sq, "release")   # a stale group of a release killed before its finally goes first
    units = _plugins(host)
    if units is not None:
        return _start_plugins(sq, board, repo, units)
    last = _last_tag(host, "v*")
    subjects, bodies = _commits(host, last)
    if not subjects:
        raise SquadError(f"{repo}: nothing to release")
    from .quality import not_verified, require_accepted
    rows = require_accepted(sq, repo, run_git(host, "rev-parse", "HEAD"))
    ok, suite = full_suite(sq, repo)
    if not ok:
        raise SquadError(f"{repo}: full suite failed, nothing released: {'; '.join(suite.splitlines())}")
    version = next_version(last, subjects, bodies)
    notes = changelog(version, subjects, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    extra = not_verified(rows)
    if extra:
        notes += "\n### Not verified\n\n" + "\n".join(extra) + "\n"
    _prepend(host / "CHANGELOG.md", notes)
    package = host / "package.json"
    if package.exists():
        _set_version(package, version.lstrip("v"))
    run_git(host, "add", "CHANGELOG.md", *(["package.json"] if package.exists() else []))
    run_git(host, "commit", "-q", "-m", f"chore(release): {version}")
    run_git(host, "push", "-q", str(hub.hub_path(sq.root, repo)), f"{base}:{base}")
    run_git(host, "push", "-q", "origin", base)
    url = run_gh(host, "pr", "create", "--base", "main", "--head", base, "--title", f"release {version}",
                 "--body", f"{notes}\n## Full suite\n\n{suite}\n")
    pr = int(url.rstrip("/").rsplit("/", 1)[-1])
    board.call("milestone", "add", version)
    for item in board.call("list", "--status", "done", "--repo", repo):
        if item["milestone"] is None:
            board.call("edit", item["key"], "--milestone", version)
    _pending(sq, repo).write_text(json.dumps({"version": version, "pr": pr}), encoding="utf-8")
    return {"version": version, "pr": pr}


@_removes_release_group
def finish(sq: Squad, board: Board, repo: str) -> dict:
    pending = _pending(sq, repo)
    if not pending.exists():
        raise SquadError(f"{repo}: no release in progress")
    data = json.loads(pending.read_text(encoding="utf-8"))
    host, base = sq.root / repo, sq.base_branch
    units = data.get("units")
    tags = [u["tag"] for u in units] if units else [data["version"]]
    milestones = [f"{u['name']} {u['version']}" for u in units] if units else [data["version"]]
    state = json.loads(run_gh(host, "pr", "view", str(data["pr"]), "--json", "state"))["state"]
    if state != "MERGED":
        raise SquadError(f"{repo}: release PR #{data['pr']} is not merged yet")
    run_git(host, "fetch", "-q", "origin")
    for tag in tags:
        if subprocess.run(["git", "-C", str(host), "rev-parse", "-q", "--verify", f"refs/tags/{tag}"],
                          capture_output=True).returncode != 0:   # a re-run after a stop below keeps the first tag
            run_git(host, "tag", tag, "origin/main")
    run_git(host, "push", "-q", "origin", *tags)
    if run_git(host, "branch", "--show-current") != base:
        raise SquadError(f"{repo}: tagged {', '.join(tags)}; check out '{base}' and run finish again to sync it")
    if subprocess.run(["git", "-C", str(host), "merge", "-q", "--ff-only", "origin/main"]).returncode != 0:
        run_git(host, "merge", "-q", "--no-edit", "origin/main")
    run_git(host, "push", "-q", "origin", base)
    run_git(host, "push", "-q", str(hub.hub_path(sq.root, repo)), f"{base}:{base}")
    for milestone in milestones:
        board.call("milestone", "close", milestone)
    pending.unlink()
    if units:
        return {"units": units}
    return {"version": data["version"], "tag": data["version"]}
