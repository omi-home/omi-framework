"""`lint.json`, the task `omi-lint.py check --task` judges a change against, built from the board item (pure)."""
import re

from .squad import Squad, verify_entries

_ALLOW = {
    "tests": re.compile(r"(?m)^\s*\*\*Tests:\*\*\s*may drop\s*\(\s*[^)\s<][^)]*\)"),
    "comments": re.compile(r"(?m)^\s*\*\*Comments:\*\*\s*may drop\s*\(\s*[^)\s<][^)]*\)"),
    "proof": re.compile(r"(?m)^\s*\*\*Proof:\*\*\s*not checked\s*\(\s*[^)\s<][^)]*\)"),
}


def _auto_files(files: list[str]) -> list[str]:
    """The tests, docs and README of each plugin that has a path in `files`, the plugin being the first path
    segment. A `tests/` or `docs/` folder deeper in a plugin is not among them."""
    plugins = dict.fromkeys(f.split("/")[0] for f in files if "/" in f)
    return [path for plugin in plugins for path in (f"{plugin}/tests/", f"{plugin}/docs/", f"{plugin}/README.md")]


def lint_task(sq: Squad, item: dict, excused: list[str], repo_of) -> dict:
    """The content of `lint.json`; `repo_of` maps an app path to its repo."""
    repo = item["repo"] or ""
    files = [f["path"] for f in item.get("files") or []]
    body = item.get("body") or ""
    return {"repo": repo, "base": sq.base_branch, "files": files, "auto_files": _auto_files(files),
            "allow": [name for name, marker in _ALLOW.items() if marker.search(body)],
            "excused": list(excused),
            "test_commands": [{"app": app["path"].removeprefix(repo).lstrip("/"), "command": command}
                              for app in sq.apps if repo_of(app["path"]) == repo
                              for command, _ in verify_entries(app)],
            "report": f"/runs/{item['key']}/report.md"}


def auto_covers(task: dict, path: str) -> bool:
    """True when `auto_files` of this `lint.json` covers `path`: the task may take it without asking main."""
    return any(path.startswith(entry) if entry.endswith("/") else path == entry for entry in task["auto_files"])
