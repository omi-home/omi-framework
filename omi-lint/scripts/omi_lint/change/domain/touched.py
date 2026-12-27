"""Which `lint` commands a change calls for (pure)."""
from omi_lint.shared.domain.config import App


def _folder(path: str) -> str:
    """A folder as written in the settings or lint.json, without `./` and end slash; "" for `.`."""
    path = path.removeprefix("./").strip("/")
    return "" if path == "." else path


def _below(path: str, folder: str) -> bool:
    return not folder or path == folder or path.startswith(folder + "/")


def touched_commands(apps: list[App], repo: str, changed: list[str]) -> list[tuple[App, str]]:
    """Each `lint` command of an app of `repo` (workspace-relative) with a changed path (repo-relative)
    under the app, narrowed to the command's `paths` when it has any. A path under two apps belongs to
    the deepest one."""
    repo = _folder(repo)
    inside: list[tuple[str, App]] = []
    for app in apps:
        path = _folder(app.path)
        if _below(path, repo):
            inside.append((path[len(repo):].lstrip("/"), app))
    owned: dict[str, list[str]] = {}
    for path in changed:
        owners = [folder for folder, _ in inside if _below(path, folder)]
        if owners:
            folder = max(owners, key=len)
            owned.setdefault(folder, []).append(path[len(folder):].lstrip("/"))
    return [(app, command.run) for folder, app in inside for command in app.lint
            if any(not command.paths or any(_below(path, _folder(p)) for p in command.paths)
                   for path in owned.get(folder, []))]
