"""Walk an app's files, pruning dependency/build folders and configured ignores."""
import os
from fnmatch import fnmatchcase
from typing import Iterator

IGNORED_DIRS = {
    ".git", "node_modules", ".next", "dist", "build", "out", "bin", "obj",
    ".venv", "venv", "__pycache__", "vendor", "coverage", ".omi-skills", ".omi",
}


def is_ignored(project_rel: str, globs: list[str]) -> bool:
    return any(fnmatchcase(project_rel, g) or fnmatchcase(project_rel + "/", g) for g in globs)


def iter_files(cfg, app, exts: tuple[str, ...]) -> Iterator[str]:
    """Yield app-relative POSIX paths of files ending in one of `exts`."""
    base = cfg.root / app.path
    other_apps = {a.path for a in cfg.apps if a is not app}
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        try:
            entries = list(os.scandir(base / rel_dir if rel_dir else base))
        except OSError:
            continue
        for e in entries:
            rel = f"{rel_dir}/{e.name}" if rel_dir else e.name
            if is_ignored(app.project_path(rel), cfg.ignore):
                continue
            if e.is_dir(follow_symlinks=False):
                if e.name not in IGNORED_DIRS and app.project_path(rel) not in other_apps:
                    stack.append(rel)
            elif e.name.endswith(exts):
                yield rel
