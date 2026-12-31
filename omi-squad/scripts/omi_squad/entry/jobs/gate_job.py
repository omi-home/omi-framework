"""Gate slot work: the change's facts, omi-lint, verify commands, rebase on develop (lockfiles
regenerated), fast-forward develop.

python3 gate_job.py change --repo DIR --branch task/KEY [--base develop]
python3 gate_job.py lint   --root DIR --task FILE
python3 gate_job.py verify --cwd DIR --log FILE [--coverage PATH] -- COMMAND
python3 gate_job.py untested --root DIR --task FILE --app PATH --coverage FILE
python3 gate_job.py rebase --repo DIR --branch task/KEY [--base develop]
python3 gate_job.py ff     --repo DIR --branch task/KEY [--base develop]
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath

from jobkit import JobError, git, lines, ok, run

LOCKFILES = {"go.sum": "go mod tidy", "package-lock.json": "npm install --package-lock-only",
             "pnpm-lock.yaml": "pnpm install --lockfile-only", "uv.lock": "uv lock"}
NO_EDITOR = {**os.environ, "GIT_EDITOR": "true"}
LINT_UPDATE = "; update it: claude plugin update omi-lint@omi-framework"


def _checkout(repo, branch: str) -> None:
    git(repo, "fetch", "-q", "--prune", "origin")
    if not ok(repo, "rev-parse", "--verify", "-q", f"origin/{branch}"):
        raise JobError(f"{branch} is not on the hub")
    git(repo, "checkout", "-q", "-f", "-B", branch, f"origin/{branch}")


def _patch_id(repo, base: str, branch: str) -> str | None:
    """First field of `git patch-id --stable` of the base...branch diff, None when the diff is empty."""
    diff = git(repo, "diff", f"origin/{base}...origin/{branch}", check=False)
    if not diff:
        return None
    result = subprocess.run(["git", "-C", str(repo), "patch-id", "--stable"], input=diff, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    fields = result.stdout.split()
    return fields[0] if fields else None


def _browser_files(tracked: list[str]) -> list[str]:
    """The `*.browser.mjs` files tracked on the branch (repo-relative, in tree order): the gate runs each as a
    browser step for a web task (OMI-361). `git ls-files` reads the gate clone's working tree, which may sit on
    another branch, so list the branch's own tree and keep the suffix."""
    return [path for path in tracked if path.endswith(".browser.mjs")]


def change(args) -> dict:
    git(args.repo, "fetch", "-q", "--prune", "origin")
    changed = lines(git(args.repo, "-c", "core.quotepath=off", "diff", "--no-renames", "--name-only",
                        f"origin/{args.base}...origin/{args.branch}"))
    tracked = lines(git(args.repo, "-c", "core.quotepath=off", "ls-tree", "-r", "--name-only",
                        f"origin/{args.branch}"))
    existing = set(tracked)
    return {"empty": not changed, "patch_id": _patch_id(args.repo, args.base, args.branch),
            "browser_files": _browser_files(tracked),
            "files": [p for p in changed if p in existing], "deleted": [p for p in changed if p not in existing]}


def _omi_lint(*argv: str) -> tuple[subprocess.CompletedProcess, str]:
    """One omi-lint run, and the line that says what went wrong: the last of stderr, else the exit code."""
    script = Path(os.environ.get("OMI_LINT_DIR") or "/opt/omi/omi-lint") / "scripts" / "omi-lint.py"
    result = subprocess.run([sys.executable, str(script), *argv, "--json"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    return result, (result.stderr.strip().splitlines() or [f"omi-lint: exit {result.returncode}"])[-1]


def lint(args) -> dict:
    """omi-lint's JSON on the task's change and the tree. Anything but a verdict on the change is an error, so
    nothing passes unchecked."""
    result, last = _omi_lint("check", "--root", args.root, "--task", args.task)
    if result.returncode not in (0, 1):
        raise JobError(last + (LINT_UPDATE if "unrecognized arguments" in last else ""))
    try:
        payload = json.loads(result.stdout)
    except ValueError:   # a crash also exits 1
        raise JobError(last) from None
    if "change" not in payload:
        # Before `--task` existed, argparse read it as short for `--tasks` and checked only the tree.
        raise JobError(f"omi-lint: it does not know --task{LINT_UPDATE}")
    if any(v.get("rule") == "linters" for v in payload["change"]):   # the linters print to stderr
        payload["linter_output"] = "\n".join(l.replace("```", "'''") for l in result.stderr.splitlines()[-40:])
    return {"ok": result.returncode == 0, **payload}


def untested(args) -> dict:
    """The added lines no test runs, by the coverage file. A report only, so a failure is named, never raised."""
    result, last = _omi_lint("untested", "--root", args.root, "--task", args.task, "--app", args.app,
                             "--coverage", args.coverage)
    if result.returncode == 0:
        try:
            return {"untested": json.loads(result.stdout)["untested"], "error": None}
        except (ValueError, KeyError, TypeError):
            pass
    return {"untested": [], "error": last}


def verify(args) -> dict:
    if args.coverage:   # one left by an earlier run must not be read as this run's
        (Path(args.cwd) / args.coverage).unlink(missing_ok=True)
    command = " ".join(args.cmd)
    start = time.monotonic()
    result = subprocess.run(command, shell=True, cwd=args.cwd, capture_output=True, text=True, encoding="utf-8",
                            errors="replace")
    seconds = int(time.monotonic() - start)
    output = result.stdout + result.stderr
    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(f"$ {command}\n{output}\nexit {result.returncode}\n", encoding="utf-8")
    return {"ok": result.returncode == 0, "exit": result.returncode, "seconds": seconds,
            "tail": "\n".join(output.splitlines()[-40:])}


def _regenerate(repo, paths: list[str]) -> None:
    for path in paths:
        name = PurePosixPath(path).name
        command = os.environ.get(f"OMI_LOCKFILE_CMD_{name}", LOCKFILES[name])
        git(repo, "checkout", "--ours", "--", path)   # during a rebase "ours" is the develop side
        folder = Path(repo) / PurePosixPath(path).parent
        result = subprocess.run(command, shell=True, cwd=folder, capture_output=True, text=True)
        if result.returncode != 0:
            raise JobError(f"'{command}' failed in {PurePosixPath(path).parent}: {result.stderr.strip()[-200:]}")
        git(repo, "add", "--", path)


def _abort(repo, branch: str) -> None:
    git(repo, "rebase", "--abort", check=False)
    git(repo, "checkout", "-q", "-f", "-B", branch, f"origin/{branch}")


def rebase(args) -> dict:
    repo = args.repo
    _checkout(repo, args.branch)
    if ok(repo, "merge-base", "--is-ancestor", f"origin/{args.base}", "HEAD"):
        return {"ok": True, "noop": True, "head_sha": git(repo, "rev-parse", "HEAD"), "conflicts": []}
    if not ok(repo, "rebase", "-q", f"origin/{args.base}"):
        while True:
            conflicts = lines(git(repo, "diff", "--name-only", "--diff-filter=U"))
            if not conflicts or any(PurePosixPath(p).name not in LOCKFILES for p in conflicts):
                _abort(repo, args.branch)
                return {"ok": False, "noop": False, "head_sha": git(repo, "rev-parse", "HEAD"),
                        "conflicts": conflicts}
            try:
                _regenerate(repo, conflicts)
            except JobError:
                _abort(repo, args.branch)   # never leave the gate clone mid-rebase for the next task
                raise
            if subprocess.run(["git", "-C", str(repo), "rebase", "--continue"], capture_output=True,
                              env=NO_EDITOR).returncode == 0:
                break
    git(repo, "push", "-q", "--force-with-lease", "origin", f"HEAD:refs/heads/{args.branch}")
    return {"ok": True, "noop": False, "head_sha": git(repo, "rev-parse", "HEAD"), "conflicts": []}


def ff(args) -> dict:
    repo = args.repo
    _checkout(repo, args.branch)
    if not ok(repo, "push", "-q", "origin", f"HEAD:refs/heads/{args.base}"):
        return {"ok": False, "error": "develop moved"}
    git(repo, "push", "-q", "origin", "--delete", args.branch, check=False)
    git(repo, "fetch", "-q", "--prune", "origin")
    return {"ok": True, "develop_sha": git(repo, "rev-parse", f"origin/{args.base}")}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gate_job.py")
    p.add_argument("command", choices=("change", "lint", "verify", "untested", "rebase", "ff"))
    p.add_argument("--repo")
    p.add_argument("--branch")
    p.add_argument("--base", default="develop")
    p.add_argument("--root")
    p.add_argument("--task")
    p.add_argument("--cwd")
    p.add_argument("--log")
    p.add_argument("--app")
    p.add_argument("--coverage")
    return p


if __name__ == "__main__":
    sys.exit(run({"change": change, "lint": lint, "verify": verify, "untested": untested, "rebase": rebase, "ff": ff},
                 parser()))
