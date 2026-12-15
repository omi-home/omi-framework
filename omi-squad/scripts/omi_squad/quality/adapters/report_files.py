"""The quality reports on disk and the git facts they need: acceptance.md / criteria.md of the quality chores,
the hub sha, a task's recorded merge and the folders or files a merge touched."""
import json
import re
import subprocess
from pathlib import Path

from ..domain.report import _criterion_texts
from ...shared.adapters.git import Git
from ...shared.domain.errors import SquadError
from ...shared.domain.paths import hub_path, runs_dir
from ...shared.domain.squad import Squad


def write_criteria(path: Path, rows: list[dict]) -> None:
    Path(path).write_text("".join(f"- {row['id']}: {row['text']} (from {row['source']})\n" for row in rows),
                          encoding="utf-8", newline="\n")


def report_sha(path: Path) -> str | None:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"^develop:\s*(\S+)", text, re.M)
    return m.group(1) if m else None


class ReportFiles:
    """`sq` is the workspace's settings; `board` finds the quality chores and the task files of a feature."""

    def __init__(self, sq: Squad, board, git: Git):
        self.sq, self.board, self.git = sq, board, git

    write_criteria = staticmethod(write_criteria)
    report_sha = staticmethod(report_sha)

    def reports(self, repo: str) -> list[tuple[str, Path]]:
        """All (chore key, acceptance.md) for the repo, newest first by (mtime, board order)."""
        found = []
        for item in self.board.call("list", "--repo", repo):
            if item.get("kind") != "chore" or item.get("title") != f"Quality control before release of {repo}":
                continue
            path = runs_dir(self.sq, item["key"]) / "acceptance.md"
            if path.exists():
                found.append((path.stat().st_mtime_ns, item["key"], path))
        return [(key, path) for _, key, path in sorted(found, reverse=True)]

    def criterion_texts(self, key: str) -> dict[str, str]:
        """id -> criterion text from the chore's criteria.md ({} when there is none)."""
        path = runs_dir(self.sq, key) / "criteria.md"
        return _criterion_texts(path.read_text(encoding="utf-8")) if path.exists() else {}

    def hub_sha(self, repo: str) -> str:
        sha = self.git.run(hub_path(self.sq, repo), "rev-parse", f"refs/heads/{self.sq.base_branch}", check=False)
        if not sha:
            raise SquadError(f"{repo}: no hub {self.sq.base_branch}")
        return sha

    def merge_sha(self, task_key: str) -> tuple[str | None, str | None]:
        """(merge sha, develop-before-ff sha) from the task's state; (None, None) with no recorded merge.

        `before_sha` is None for merges recorded before pipeline recorded it (then `sha^..sha` is the fallback).
        shortcut: tasks finished outside the squad are not seen, record their merge sha if that becomes common.
        """
        state_path = runs_dir(self.sq, task_key) / "state.json"
        if not state_path.is_file():
            return None, None
        try:
            merge = json.loads(state_path.read_text(encoding="utf-8")).get("merge_result", {})
        except (OSError, ValueError):
            return None, None
        if merge.get("kind") != "merged":
            return None, None
        return merge.get("detail"), merge.get("before_sha")

    def before(self, host: Path, sha: str, tag: str | None) -> bool:
        """True when the merge is already in a release: contained by `tag`."""
        return tag is None or subprocess.run(["git", "-C", str(host), "merge-base", "--is-ancestor", sha, tag],
                                             capture_output=True).returncode == 0

    def touched_folders(self, host: Path, sha: str, units: list[dict], before_sha: str | None = None) -> set[str]:
        """Folders of the plugin `units` the merge `sha` touched: `git diff --name-only <before>..<sha>`
        (the whole task range; `before` is develop before the ff), falling back to `<sha>^ <sha>`."""
        folders = {unit["folder"] for unit in units}
        if not folders:
            return set()
        # `<before>..<sha>` when recorded (the whole rebased task range), else the last commit only.
        argv = (["git", "-C", str(host), "diff", "--name-only", f"{before_sha}..{sha}"] if before_sha
                else ["git", "-C", str(host), "diff", "--name-only", f"{sha}^", sha])
        result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
        if result.returncode != 0:
            return folders   # no parent / bad sha: treat every unit as touched (never skip a feature)
        touched = set()
        for path in result.stdout.splitlines():
            top = path.split("/", 1)[0]
            touched.update(folder for folder in folders
                           if folder == top or path == folder or path.startswith(folder + "/"))
        return touched

    def touched(self, hb: Path, old_sha: str, new_sha: str, files: set[str]) -> bool:
        """True when a commit in old..new touched any of `files` (empty set: touched)."""
        if not files or old_sha == new_sha:
            return old_sha != new_sha and not files
        try:
            changed = self.git.run(hb, "diff", "--name-only", f"{old_sha}..{new_sha}")
        except SquadError:   # a bad sha range: treat as touched, as the old None did
            return True
        touched = set(changed.splitlines())
        return bool(touched & files)

    def feature_files(self, feature_key: str) -> set[str]:
        """Repo-relative files of the done tasks under a feature (its task files)."""
        files = set()
        for item in self.board.call("list", "--repo", self.board.show(feature_key).get("repo") or ""):
            if item.get("parent") == feature_key and item.get("kind") in ("task", "bug", "chore"):
                for f in item.get("files", []):
                    files.add(f["path"] if isinstance(f, dict) else str(f))
        return files
