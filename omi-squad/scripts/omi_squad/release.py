"""Release of one repo (spec 6.11): version from Conventional Commits, CHANGELOG, PR develop -> main.

The user merges the PR on GitHub; `finish` then tags main, syncs develop, closes the milestone.
Only this module runs `gh`, and only on the host. Runs only when no task is in flight.
"""
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import docker, hub, runs
from .board import Board
from .config import InfraError, Squad, SquadError, repo_of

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
        if kind == "chore" and text.startswith("v") and m.group(2) == "(release)":
            continue   # earlier release commits
        groups["Features" if kind == "feat" else "Fixes" if kind == "fix" else "Other"].append(text)
    out = [f"## {version} ({date})", ""]
    for title, entries in groups.items():
        if entries:
            out += [f"### {title}", "", *[f"- {e}" for e in entries], ""]
    return "\n".join(out)


def _pending(sq: Squad, repo: str) -> Path:
    return sq.root / ".omi" / "squad" / f"release-{repo.replace('/', '--')}.json"


def full_suite(sq: Squad, repo: str) -> tuple[bool, str]:
    """Every app's verify on hub develop, in the gate slot."""
    docker.up(sq)
    for host, target in ((sq.root / ".omi" / "omi-setting.json", "/ws/.omi/omi-setting.json"),):
        docker.write_file(sq, "gate", target, host.read_text(encoding="utf-8"))
    runs.job(sq, "gate", "slot_job", "prepare", "--repo", f"/ws/{repo}", "--hub",
             f"/hub/{hub.hub_path(sq.root, repo).name}", "--branch", sq.base_branch, "--base", sq.base_branch)
    lines, ok = [], True
    for app in sq.apps:
        if repo_of(sq.root, app["path"]) != repo:
            continue
        for cmd in app.get("verify", []):
            done = runs.job(sq, "gate", "gate_job", "verify", "--cwd", f"/ws/{app['path']}",
                            "--log", f"/runs/release-{repo.replace('/', '--')}.log", "--", cmd)
            ok &= done["ok"]
            lines.append(f"{cmd}: {'ok' if done['ok'] else 'FAIL exit ' + str(done['exit'])}")
    return ok, "\n".join(lines) or "(no verify commands)"


def _commits(host: Path, since: str | None) -> tuple[list[str], list[str]]:
    log = run_git(host, "log", "--format=%s%x1f%b%x1e", *([f"{since}..HEAD"] if since else []))
    pairs = [entry.strip().split("\x1f", 1) for entry in log.split("\x1e") if entry.strip()]
    return [p[0] for p in pairs], [p[1] if len(p) > 1 else "" for p in pairs]


def start(sq: Squad, board: Board, repo: str) -> dict:
    busy = [i["key"] for i in board.call("list") if i["stage"] in ACTIVE]
    if busy:
        raise SquadError(f"tasks still in flight: {', '.join(busy)}; release when they stop")
    host, base = sq.root / repo, sq.base_branch
    hub.sync(sq, repo)
    if run_git(host, "branch", "--show-current") != base:
        raise SquadError(f"{repo}: check out '{base}' first")
    describe = subprocess.run(["git", "-C", str(host), "describe", "--tags", "--abbrev=0", "--match", "v*"],
                              capture_output=True, text=True)
    last = describe.stdout.strip() if describe.returncode == 0 else None
    subjects, bodies = _commits(host, last)
    if not subjects:
        raise SquadError(f"{repo}: nothing to release")
    ok, suite = full_suite(sq, repo)
    if not ok:
        raise SquadError(f"{repo}: full suite failed, nothing released: {'; '.join(suite.splitlines())}")
    version = next_version(last, subjects, bodies)
    notes = changelog(version, subjects, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    log_file = host / "CHANGELOG.md"
    log_file.write_text(notes + "\n" + (log_file.read_text(encoding="utf-8") if log_file.exists() else ""),
                        encoding="utf-8", newline="\n")
    package = host / "package.json"
    if package.exists():
        data = json.loads(package.read_text(encoding="utf-8"))
        data["version"] = version.lstrip("v")
        package.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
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


def finish(sq: Squad, board: Board, repo: str) -> dict:
    pending = _pending(sq, repo)
    if not pending.exists():
        raise SquadError(f"{repo}: no release in progress")
    data = json.loads(pending.read_text(encoding="utf-8"))
    host, base, version = sq.root / repo, sq.base_branch, data["version"]
    state = json.loads(run_gh(host, "pr", "view", str(data["pr"]), "--json", "state"))["state"]
    if state != "MERGED":
        raise SquadError(f"{repo}: release PR #{data['pr']} is not merged yet")
    run_git(host, "fetch", "-q", "origin")
    if subprocess.run(["git", "-C", str(host), "rev-parse", "-q", "--verify", f"refs/tags/{version}"],
                      capture_output=True).returncode != 0:   # a re-run after a stop below keeps the first tag
        run_git(host, "tag", version, "origin/main")
    run_git(host, "push", "-q", "origin", version)
    if run_git(host, "branch", "--show-current") != base:
        raise SquadError(f"{repo}: tagged {version}; check out '{base}' and run finish again to sync it")
    if subprocess.run(["git", "-C", str(host), "merge", "-q", "--ff-only", "origin/main"]).returncode != 0:
        run_git(host, "merge", "-q", "--no-edit", "origin/main")
    run_git(host, "push", "-q", "origin", base)
    run_git(host, "push", "-q", str(hub.hub_path(sq.root, repo)), f"{base}:{base}")
    board.call("milestone", "close", version)
    pending.unlink()
    return {"version": version, "tag": version}
