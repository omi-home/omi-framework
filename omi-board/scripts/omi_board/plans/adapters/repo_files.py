"""Files a plan import and files-check read: the plan, the workspace's setting and repos, a repo's test files."""
import json
import os
import subprocess
from pathlib import Path

from omi_board.plans.domain.usage_scan import SUFFIXES
from omi_board.shared.adapters.workspace_root import id_prefix
from omi_board.shared.domain.errors import BoardError

_SKIP = {"venv", "node_modules", "__pycache__", "build", "dist", "target"}   # plus any folder starting with "."


class RepoFiles:
    """`root` is the workspace; `repo_dir` the repo whose tests files-check reads (None when none is checked)."""

    def __init__(self, root, repo_dir=None):
        self.root = Path(root)
        self.repo_dir = Path(repo_dir) if repo_dir is not None else None
        self._texts = {}

    def read_plan(self, path):
        try:
            return Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise BoardError(f"cannot read plan {path}: {exc.strerror}") from None

    def relative(self, path):
        """POSIX path of `path` relative to the workspace, or its absolute path when it is outside."""
        try:
            return Path(path).resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return Path(path).resolve().as_posix()

    def is_file(self, rel):
        return (self.root / rel).is_file() or (self.repo_dir is not None and (self.repo_dir / rel).is_file())

    def is_folder(self, rel):
        base = self.repo_dir if self.repo_dir is not None else self.root
        return (base / rel).is_dir()

    def repo_name(self):
        """The repo's path from the workspace (`sandbox/shop`); the folder's name for the workspace root
        or a repo outside it, and "" when no repo is checked."""
        if self.repo_dir is None:
            return ""
        try:
            rel = self.repo_dir.resolve().relative_to(self.root.resolve())
        except ValueError:
            return self.repo_dir.name   # outside the workspace
        return "/".join(rel.parts) or self.repo_dir.name

    def id_prefix(self):
        return id_prefix(self.root)

    def workspace_repos(self):
        """Git repos (POSIX path relative to root) of the `skills.apps[].path` entries of .omi/omi-setting.json, once each."""
        try:
            setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
            apps = setting["skills"]["apps"]
        except (OSError, ValueError, KeyError, TypeError):
            return []
        repos, base = [], self.root.resolve()
        for app in apps if isinstance(apps, list) else []:
            if not isinstance(app, dict) or not isinstance(app.get("path"), str):
                continue
            done = subprocess.run(["git", "-C", str(base / app["path"]), "rev-parse", "--show-toplevel"],
                                  capture_output=True, text=True)
            top = Path(done.stdout.strip()).resolve() if done.returncode == 0 else None
            if top and base in top.parents and top.relative_to(base).as_posix() not in repos:
                repos.append(top.relative_to(base).as_posix())
        return repos

    def has_repo(self):
        return self.repo_dir is not None and self.repo_dir.is_dir()

    def tests(self):
        """POSIX paths, relative to the repo, of the test files under any `tests` folder, sorted."""
        found = []
        for top, dirnames, filenames in os.walk(self.repo_dir):
            dirnames[:] = [d for d in dirnames if d not in _SKIP and not d.startswith(".")]
            rel = Path(top).relative_to(self.repo_dir).parts
            if "tests" in rel:
                found += [Path(top, f).relative_to(self.repo_dir).as_posix() for f in filenames if f.endswith(SUFFIXES)]
        return sorted(found)

    def sources(self):
        """POSIX paths, relative to the repo, of every .py source outside the skip folders, sorted."""
        found = []
        for top, dirnames, filenames in os.walk(self.repo_dir):
            dirnames[:] = [d for d in dirnames if d not in _SKIP and not d.startswith(".")]
            found += [Path(top, f).relative_to(self.repo_dir).as_posix() for f in filenames if f.endswith(".py")]
        return sorted(found)

    def read(self, rel):
        """A repo file's text, read once ("" when it cannot be read)."""
        if rel not in self._texts:
            try:
                self._texts[rel] = (self.repo_dir / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                self._texts[rel] = ""
        return self._texts[rel]
