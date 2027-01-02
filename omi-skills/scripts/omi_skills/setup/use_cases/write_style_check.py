"""write_style_check: the script that refuses style values outside the tokens file, and its command in `lint`."""
import posixpath
import re
import shlex

from ..ports import AppFiles, SettingsFile, Templates
from .write_lint import add_lint, find_app

SCRIPT = "scripts/check-tokens.mjs"
STACKS = ("react", "nextjs")
# The script alone with any arguments; a command that goes on with `&&` and the like is the user's own.
_OURS = re.compile(rf"node {re.escape(SCRIPT)}(?: [^&|;]*)?")


def _inside_app(tokens: str) -> str:
    """`tokens` with `/` and without `.` and `..` parts."""
    path = posixpath.normpath(tokens.replace("\\", "/"))
    if path.startswith("/") or re.match("[A-Za-z]:", path) or path.split("/")[0] == "..":
        raise ValueError("--tokens must be a file inside the app")
    return path


def _replace_older(app: dict, command: str) -> bool:
    """Put `command` in the place of an earlier run's, one per list; an entry keeps its other keys."""
    replaced = False
    for key in ("lint", "verify"):
        kept, found = [], False
        for entry in app.get(key, []):
            run = entry.get("run") if isinstance(entry, dict) else entry
            if _OURS.fullmatch(str(run)):
                if found:
                    continue
                found = True
                entry = {**entry, "run": command} if isinstance(entry, dict) else command
            kept.append(entry)
        if kept != app.get(key, []):
            app[key], replaced = kept, True
    return replaced


def write_style_check(root, app_path: str, tokens: str, templates: Templates, files: AppFiles,
                      settings: SettingsFile) -> list[str]:
    """Write the script over an older one, add its command once; return the lines to print."""
    data = settings.read(root) or {}
    path, app = find_app(data, app_path)
    if app.get("stack") not in STACKS:
        raise ValueError("--tokens is for react and nextjs apps")
    tokens, folder = _inside_app(tokens), root / path
    if not settings.is_file(folder / tokens):
        raise ValueError(f"no such tokens file: {(folder / tokens).relative_to(root).as_posix()}")

    lines = []
    script, text = folder / SCRIPT, templates.style()
    there = files.present(script)
    if not there or files.read(script) != text:
        files.write(script, text)
        lines.append(f"{'updated' if there else 'created'} {script.relative_to(root).as_posix()}")
    source = "src" if templates.is_dir(folder / "src") else "."
    command = f"node {SCRIPT} {source} {shlex.quote(tokens)}"
    replaced = _replace_older(app, command)
    change = add_lint(app, command) or (f"added {command} to lint" if replaced else None)
    if change:
        settings.save(root, data)
        lines.append(f"{change} of {path}")
    lines.append("install if missing: npm install --save-dev typescript@6")
    return lines
