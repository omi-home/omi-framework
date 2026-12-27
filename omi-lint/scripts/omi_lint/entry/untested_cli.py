"""Command line: omi-lint.py untested --root DIR --task FILE --app PATH --coverage FILE [--json]

Names the added lines of `<root>/<task.repo>` that the coverage file counts as never run. A report,
not a rule: exit 0 with or without findings, 2 for a file that cannot be read or is of an unknown form.
"""
import argparse
import json
import os
import posixpath
import sys
from pathlib import Path

from omi_lint.change.adapters.git_change import GitChange
from omi_lint.change.domain.coverage import parse_coverage
from omi_lint.change.domain.task_file import parse_task
from omi_lint.change.use_cases.find_untested import find_untested
from omi_lint.shared.domain.config import ConfigError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="omi-lint.py untested",
                                description="Name the change's added lines no test runs (a report only).")
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--task", metavar="FILE", required=True, help="the lint.json task file")
    p.add_argument("--app", metavar="PATH", required=True, help="the app's workspace-relative path")
    p.add_argument("--coverage", metavar="FILE", required=True, help="a Go coverprofile or lcov file")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    return p


def _read(what: str, path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"cannot read {what} {path}: {getattr(e, 'strerror', None) or e}") from e


def _in_repo(app: str, repo: str) -> str:
    """The app's path relative to the repo, "" for the repo itself; both are workspace-relative."""
    relative = posixpath.relpath(posixpath.normpath(app.replace("\\", "/")), posixpath.normpath(repo))
    if relative.split("/")[0] == "..":
        raise ConfigError(f"app {app} is not in the task's repo {repo}")
    return "" if relative == "." else relative


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        task = parse_task(_read("task", args.task))
        app_path = _in_repo(args.app, task.repo)
        coverage = parse_coverage(_read("coverage", args.coverage))
        found = find_untested(app_path, coverage, GitChange(Path(args.root) / task.repo, task.base))
    except ConfigError as e:
        print(f"omi-lint: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"untested": [v.as_dict() for v in found]}, ensure_ascii=False))
        return 0
    for v in found:
        print(v.format())
    print(f"omi-lint: {len(found)} untested place(s) in the change (report only)")
    return 0
