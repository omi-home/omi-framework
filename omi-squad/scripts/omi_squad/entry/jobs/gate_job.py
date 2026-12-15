"""Gate slot work: scope check, verify commands, rebase on develop (lockfiles regenerated), fast-forward develop.

python3 gate_job.py scope  --repo DIR --branch task/KEY --files PATH... [--base develop]
python3 gate_job.py verify --cwd DIR --log FILE -- COMMAND
python3 gate_job.py rebase --repo DIR --branch task/KEY [--base develop]
python3 gate_job.py ff     --repo DIR --branch task/KEY [--base develop]
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

from jobkit import JobError, git, lines, ok, run

LOCKFILES = {"go.sum": "go mod tidy", "package-lock.json": "npm install --package-lock-only",
             "pnpm-lock.yaml": "pnpm install --lockfile-only", "uv.lock": "uv lock"}
NO_EDITOR = {**os.environ, "GIT_EDITOR": "true"}


def _checkout(repo, branch: str) -> None:
    git(repo, "fetch", "-q", "--prune", "origin")
    if not ok(repo, "rev-parse", "--verify", "-q", f"origin/{branch}"):
        raise JobError(f"{branch} is not on the hub")
    git(repo, "checkout", "-q", "-f", "-B", branch, f"origin/{branch}")


def scope(args) -> dict:
    git(args.repo, "fetch", "-q", "--prune", "origin")
    changed = lines(git(args.repo, "diff", "--name-only", f"origin/{args.base}...origin/{args.branch}"))
    allowed = args.files or []
    outside = [path for path in changed
               if not any(path == a or (a.endswith("/") and path.startswith(a)) for a in allowed)]
    return {"ok": not outside, "outside": outside}


def verify(args) -> dict:
    command = " ".join(args.cmd)
    result = subprocess.run(command, shell=True, cwd=args.cwd, capture_output=True, text=True, encoding="utf-8",
                            errors="replace")
    output = result.stdout + result.stderr
    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(f"$ {command}\n{output}\nexit {result.returncode}\n", encoding="utf-8")
    return {"ok": result.returncode == 0, "exit": result.returncode, "tail": "\n".join(output.splitlines()[-40:])}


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
    p.add_argument("command", choices=("scope", "verify", "rebase", "ff"))
    p.add_argument("--repo")
    p.add_argument("--branch")
    p.add_argument("--base", default="develop")
    p.add_argument("--files", nargs="*")
    p.add_argument("--cwd")
    p.add_argument("--log")
    return p


if __name__ == "__main__":
    sys.exit(run({"scope": scope, "verify": verify, "rebase": rebase, "ff": ff}, parser()))
