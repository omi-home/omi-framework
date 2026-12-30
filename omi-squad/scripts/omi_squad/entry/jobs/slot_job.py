"""Engineer/reviewer slot git work: prepare a task branch, push what the agent did, reset the slot.

python3 slot_job.py prepare --repo DIR --hub HUB.git --branch task/KEY [--base develop] [--keep-work]
python3 slot_job.py finish  --repo DIR --branch task/KEY --message MSG [--base develop]
python3 slot_job.py rescue  --repo DIR --branch task/KEY --message MSG [--base develop]
python3 slot_job.py reset   --repo DIR [--base develop] [--delete task/KEY]
"""
import argparse
import subprocess
import sys
from pathlib import Path

from jobkit import JobError, git, lines, ok, run


def prepare(args) -> dict:
    repo = Path(args.repo)
    rescued = False
    if not (repo / ".git").exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        git(repo.parent, "clone", "-q", str(args.hub), repo.name)
    else:
        (repo / ".git" / "index.lock").unlink(missing_ok=True)   # a git killed with its container; none runs now
        if args.keep_work:
            rescued = rescue(args)["pushed"]   # the checkout below would drop work the hub never got
        git(repo, "fetch", "-q", "--prune", "--tags", "--force", "origin")
    remote = f"origin/{args.branch}"
    created = not ok(repo, "rev-parse", "--verify", "-q", remote)
    git(repo, "checkout", "-q", "-B", args.branch, f"origin/{args.base}" if created else remote)
    return {"branch": args.branch, "base_sha": git(repo, "rev-parse", f"origin/{args.base}"),
            "head_sha": git(repo, "rev-parse", "HEAD"), "created": created, "rescued": rescued}


def finish(args) -> dict:
    repo = args.repo
    in_rebase = any((Path(repo) / git(repo, "rev-parse", "--git-path", name)).exists()
                    for name in ("rebase-merge", "rebase-apply/rebasing"))   # a stopped `git am` is no rebase
    if in_rebase:
        # Mid-rebase HEAD is detached and the tree holds conflict markers: push the branch's tip from before it.
        return _push(args, f"refs/heads/{args.branch}", False)
    git(repo, "add", "-A")
    leftovers = not ok(repo, "diff", "--cached", "--quiet")
    if leftovers:
        git(repo, "commit", "-q", "-m", args.message)
    return _push(args, "HEAD", leftovers)


def _push(args, ref: str, leftovers: bool) -> dict:
    """Push `ref` to the hub's task branch."""
    repo = args.repo
    git(repo, "push", "-q", "--force-with-lease", "origin", f"{ref}:refs/heads/{args.branch}")
    git(repo, "fetch", "-q", "origin")
    return {"head_sha": git(repo, "rev-parse", ref), "committed_leftovers": leftovers,
            "files": lines(git(repo, "diff", "--name-only", f"origin/{args.base}...{ref}"))}


def rescue(args) -> dict:
    """`finish` for a slot whose host command was killed, only when it holds work never pushed. Compares with the
    local tracking ref, before any fetch: the hub's branch may have been rebased since the last push."""
    repo = Path(args.repo)
    if not (repo / ".git").exists():
        return {"pushed": False}
    (repo / ".git" / "index.lock").unlink(missing_ok=True)   # a git killed with its container; none runs now
    # Half a rebase detaches HEAD; the abort fails harmlessly when none runs.
    abort = subprocess.run(["git", "-C", str(repo), "rebase", "--abort"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    branch = git(repo, "branch", "--show-current")
    ref = f"refs/heads/{args.branch}"
    remote = f"refs/remotes/origin/{args.branch}"
    known = remote if ok(repo, "rev-parse", "--verify", "-q", remote) else f"origin/{args.base}"
    dirty = bool(git(repo, "status", "--porcelain"))
    if not branch:
        # A slot a finished run left detached (its push done) holds nothing new: clean, and neither HEAD nor
        # the task branch ahead of what the hub knows. Anything else detached stays an error, never dropped.
        if not dirty and git(repo, "rev-list", "--count", f"{known}..HEAD") == "0" and \
                (not ok(repo, "rev-parse", "--verify", "-q", ref) or
                 git(repo, "rev-list", "--count", f"{known}..{ref}") == "0"):
            return {"pushed": False}
        raise JobError(f"HEAD is detached: {' '.join(abort.stderr.split()) or 'no branch is checked out'}")
    if branch != args.branch and dirty:   # whose changes these are is unknown, and the next `prepare` may drop them
        raise JobError(f"uncommitted changes on {branch}, not on {args.branch}: commit or remove them first")
    if branch != args.branch and not ok(repo, "rev-parse", "--verify", "-q", ref):
        return {"pushed": False}
    if not dirty and git(repo, "rev-list", "--count", f"{known}..{ref}") == "0":
        return {"pushed": False}
    return {"pushed": True, **(finish(args) if branch == args.branch else _push(args, ref, False))}


def reset(args) -> dict:
    repo = args.repo
    git(repo, "fetch", "-q", "--prune", "origin")
    git(repo, "checkout", "-q", "-f", "-B", args.base, f"origin/{args.base}")
    git(repo, "reset", "-q", "--hard", f"origin/{args.base}")
    git(repo, "clean", "-q", "-fdx")
    if args.delete:
        git(repo, "branch", "-q", "-D", args.delete, check=False)
    return {}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="slot_job.py")
    p.add_argument("command", choices=("prepare", "finish", "rescue", "reset"))
    p.add_argument("--repo", required=True)
    p.add_argument("--hub")
    p.add_argument("--branch")
    p.add_argument("--base", default="develop")
    p.add_argument("--keep-work", action="store_true")
    p.add_argument("--message", default="chore: leftovers")
    p.add_argument("--delete")
    return p


if __name__ == "__main__":
    sys.exit(run({"prepare": prepare, "finish": finish, "rescue": rescue, "reset": reset}, parser()))
