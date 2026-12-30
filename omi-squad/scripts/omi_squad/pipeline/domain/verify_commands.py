"""Which apps' verify commands a gate runs for a task's files (pure; `repo_of` maps an app path to its repo)."""
import re
import shlex
from pathlib import PurePosixPath

from ...shared.domain.squad import Squad, _norm, covers, verify_entries


def touches_web(files) -> bool:
    """True when any path sits under a `web/` folder (…/web/main.js, web/main.js, a bare web) — the signal
    that the task touches web files and its gate wants the browser image."""
    return any("web" in PurePosixPath(str(f)).parts for f in files)


def browser_command(path: str) -> tuple[str, str]:
    """(verify command, log name) for one `*.browser.mjs` file: the gate must never let it skip silently, so
    `OMI_GATE_BROWSER=1` makes a missing playwright fail the step (OMI-361). The log name carries the file's
    repo path (`.browser.mjs` dropped, `-` for each `/`): a `-` in the
    path is doubled, so `a-b/x` and `a/b-x` get two logs."""
    stem = path.removesuffix(".browser.mjs").replace("-", "--").replace("/", "-")
    return (f"OMI_GATE_BROWSER=1 node --test {path}", f"gate-browser-{stem}.log")


def _verify_commands(sq: Squad, repo: str, repo_of, files: list[str] | None = None) \
        -> tuple[list[tuple[str, str]], list[str]]:
    """(selected (app path, command) pairs, skipped commands) for every app inside the repo; `files` (the task's)
    keeps only the commands covering one of them, None keeps all."""
    selected, skipped = [], []
    for app in sq.apps:
        if repo_of(app["path"]) != repo:
            continue
        for cmd, paths in verify_entries(app):
            if files is None or covers(app["path"], repo, paths, files):
                selected.append((app["path"], cmd))
            else:
                skipped.append(cmd)
    return selected, skipped


def _glob_re(pattern: str) -> re.Pattern:
    """One glob as a regex on `/`-separated paths: `**/` matches zero or more folders, `*` one segment,
    `?` one character; every other character is literal."""
    out = []
    i, n = 0, len(pattern)
    while i < n:
        char = pattern[i]
        if char == "*":
            if pattern[i:i + 2] == "**":
                i += 1
                if pattern[i + 1:i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 1
                else:
                    out.append(".*")
            else:
                out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(char))
        i += 1
    return re.compile("^" + "".join(out) + "$")


def related_command(app_path: str, repo: str, related: tuple[str, str], files: list[str], change: dict) \
        -> str | None:
    """The `related` command with the matching tests (sorted, quoted, relative to the app folder), `""` when none
    match, or None when a folder of the app or a non-test file in a `tests` folder of the change needs the whole
    command."""
    run, pattern = related
    base = _norm(app_path.removeprefix(repo).lstrip("/")) if repo else _norm(app_path)
    match = _glob_re(pattern)
    pattern_parts = PurePosixPath(pattern).parts
    test_root = "/".join(pattern_parts[:pattern_parts.index("tests") + 1]) if "tests" in pattern_parts else None
    test_glob = _glob_re(test_root + "/**") if test_root else None
    deleted = set(change.get("deleted", []))
    app_norm = _norm(app_path)

    def relative(path: str) -> str | None:
        norm = _norm(path)
        if base:
            if norm == base:
                return ""
            if not norm.startswith(base + "/"):
                return None
            return norm[len(base) + 1:]
        return norm

    for path in files:
        norm = _norm(path)
        if path.endswith("/") and (app_norm == norm or app_norm.startswith(norm + "/")):
            return None
        rel = relative(path)
        if rel is not None and (path.endswith("/") or not rel):
            return None

    for path in [*change.get("files", []), *deleted]:
        rel = relative(path)
        if rel is None:
            continue
        if path.endswith("/") or not rel:
            return None
        inside_tests = (test_glob.fullmatch(rel) is not None if test_glob else
                        "tests" in PurePosixPath(rel).parts[:-1])
        if inside_tests and not match.fullmatch(rel):
            return None

    tests = sorted({rel for path in [*files, *change.get("files", [])] if path not in deleted
                    for rel in [relative(path)] if rel and match.fullmatch(rel)})
    return run.replace("{tests}", " ".join(shlex.quote(test) for test in tests)) if tests else ""

