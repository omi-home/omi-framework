"""Which apps' verify commands a gate runs for a task's files (pure; `repo_of` maps an app path to its repo)."""
from pathlib import PurePosixPath

from ...shared.domain.squad import Squad, covers, verify_entries


def touches_web(files) -> bool:
    """True when any path sits under a `web/` folder (…/web/main.js, web/main.js, a bare web) — the signal
    that the task touches web files and its gate wants the browser image."""
    return any("web" in PurePosixPath(str(f)).parts for f in files)


def browser_command(path: str) -> tuple[str, str]:
    """(verify command, log name) for one `*.browser.mjs` file: the gate must never let it skip silently, so
    `OMI_GATE_BROWSER=1` makes a missing playwright fail the step (OMI-361). The log name carries the file's
    repo path (`.browser.mjs` dropped, `-` for each `/`, each `-` of the path doubled first): a `-` in the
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
