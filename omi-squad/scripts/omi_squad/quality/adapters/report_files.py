"""The quality chores' run files (acceptance.md, criteria.md), the workspace documents criteria come from,
and the git and run-state facts quality control reads. Implements the quality Reports, Docs, GitFacts and
RunState ports."""
import json
import re
import shutil
import subprocess
from pathlib import Path

from ..domain.report import _criterion_sources, _criterion_texts, parse_report
from ...shared.adapters.git import Git
from ...shared.domain.errors import SquadError
from ...shared.domain.paths import hub_path, runs_dir
from ...shared.domain.squad import Squad


def write_criteria(path: Path, rows: list[dict]) -> None:
    Path(path).write_text(
        "".join(f"- {row['id']}: {' '.join(row['text'].split())} (from {row['source']})\n" for row in rows),
        encoding="utf-8", newline="\n")


class ReportFiles:
    """`sq` is the workspace's settings; `board` finds the quality chores.
    Report methods take the quality chore's key: its files are `runs/<key>/acceptance.md` and `criteria.md`."""

    def __init__(self, sq: Squad, board, git: Git):
        self.sq, self.board, self.git = sq, board, git

    def _acceptance(self, key: str) -> Path:
        return Path(runs_dir(self.sq, key)) / "acceptance.md"

    def reports(self, repo: str) -> list[str]:
        """Keys of the repo's quality chores that have an acceptance.md, newest first by (mtime, board order)."""
        found = []
        for item in self.board.call("list", "--repo", repo):
            if item.get("kind") != "chore" or item.get("title") != f"Quality control before release of {repo}":
                continue
            path = self._acceptance(item["key"])
            if path.exists():
                found.append((path.stat().st_mtime_ns, item["key"]))
        return [key for _, key in sorted(found, reverse=True)]

    def make_run_folder(self, key: str) -> None:
        Path(runs_dir(self.sq, key)).mkdir(parents=True, exist_ok=True)

    def has_report(self, key: str) -> bool:
        return self._acceptance(key).exists()

    def rows(self, key: str) -> list[dict]:
        """The parsed rows of the chore's acceptance.md."""
        return parse_report(self._acceptance(key).read_text(encoding="utf-8"))

    def write_report(self, key: str, text: str) -> None:
        self._acceptance(key).write_text(text, encoding="utf-8", newline="\n")

    def remove_report(self, key: str) -> None:
        self._acceptance(key).unlink(missing_ok=True)

    def report_text(self, key: str) -> str | None:
        """The chore's acceptance.md as written; None without a report."""
        try:
            return self._acceptance(key).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def report_sha(self, key: str) -> str | None:
        """The `develop: <sha>` header of the chore's acceptance.md; None without a report or header."""
        try:
            text = self._acceptance(key).read_text(encoding="utf-8")
        except OSError:
            return None
        m = re.search(r"^develop:\s*(\S+)", text, re.M)
        return m.group(1) if m else None

    def write_criteria(self, key: str, rows: list[dict]) -> None:
        write_criteria(Path(runs_dir(self.sq, key)) / "criteria.md", rows)

    def criterion_texts(self, key: str) -> dict[str, str]:
        """id -> criterion text from the chore's criteria.md ({} when there is none)."""
        path = Path(runs_dir(self.sq, key)) / "criteria.md"
        return _criterion_texts(path.read_text(encoding="utf-8")) if path.exists() else {}

    def criterion_sources(self, key: str) -> dict[str, str]:
        """id -> criterion source from the chore's criteria.md ({} when there is none)."""
        path = Path(runs_dir(self.sq, key)) / "criteria.md"
        return _criterion_sources(path.read_text(encoding="utf-8")) if path.exists() else {}

    def copy_context(self, key: str, rel_paths: list[str]) -> None:
        """Copy each workspace file to `runs/<key>/context/<rel_path>`; a path that is not a file is skipped."""
        for rel in rel_paths:
            src = Path(self.sq.root) / rel
            if src.is_file():
                dst = Path(runs_dir(self.sq, key)) / "context" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)

    def snapshot_board(self, key: str) -> None:
        """Back the board up and copy that backup to `runs/<key>/context/board/.omi/board/board.db`."""
        backup = Path(self.board.call("backup")["path"])
        dst = Path(runs_dir(self.sq, key)) / "context" / "board" / ".omi" / "board" / "board.db"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(backup, dst)

    def read(self, rel_path: str) -> str | None:
        """A workspace document's text (a feature's linked spec or plan); None when it is not a file."""
        path = Path(self.sq.root) / rel_path
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def has_hub(self, repo: str) -> bool:
        return Path(hub_path(self.sq, repo)).exists()

    def hub_sha(self, repo: str) -> str:
        sha = self.git.run(Path(hub_path(self.sq, repo)), "rev-parse", f"refs/heads/{self.sq.base_branch}", check=False)
        if not sha:
            raise SquadError(f"{repo}: no hub {self.sq.base_branch}")
        return sha

    def merge_sha(self, task_key: str) -> tuple[str | None, str | None]:
        """(merge sha, develop-before-ff sha) from the task's state; (None, None) with no recorded merge.

        `before_sha` is None for merges recorded before pipeline recorded it (then `sha^..sha` is the fallback).
        shortcut: tasks finished outside the squad are not seen, record their merge sha if that becomes common.
        """
        state_path = Path(runs_dir(self.sq, task_key)) / "state.json"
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
