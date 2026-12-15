"""Which apps' verify commands a gate runs for a task's files (pure; `repo_of` maps an app path to its repo)."""
from ...shared.domain.squad import Squad, covers, verify_entries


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
