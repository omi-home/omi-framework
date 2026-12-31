"""Run the layout and naming rules on a plan's Create: paths."""
from ...shared.domain.plan_creates import parse_creates
from ...shared.domain.stacks import STACKS
from ...shared.ports import FileSource
from ..domain.file_rules import in_migrations, path_violations

_CODE_EXTS = tuple({ext for rules in STACKS.values() for ext in rules.exts})


def _plan_app(cfg, proj_path: str):
    best = None
    for app in cfg.apps:
        if app.path == "." or proj_path == app.path or proj_path.startswith(app.path + "/"):
            if best is None or len(app.path) > len(best.path):
                best = app
    return best


def _seed_dirs(cfg, files: FileSource) -> set[str]:
    seen: set[str] = set()
    for app in cfg.apps:
        rules = STACKS[app.stack]
        if rules.db_project:
            continue
        for rel in files.files(cfg, app, rules.exts):
            parts = rel.split("/")
            for i in range(len(parts) - 1):
                seen.add(app.project_path("/".join(parts[: i + 1])))
    return seen


def _creates(cfg, plan_text: str, files: FileSource, repo: str | None, tasks: set[int] | None,
             skip=frozenset()):
    prefix = f"{repo.rstrip('/')}/" if repo else ""
    for task, path, _ in parse_creates(plan_text):
        if tasks is not None and task not in tasks:
            continue
        if path in skip:
            continue
        proj = prefix + path
        if files.ignored(cfg, proj):
            continue
        yield task, path, proj


def check_plan_names(cfg, plan_text: str, files: FileSource, repo: str | None = None,
                     tasks: set[int] | None = None,
                     skip: set[str] = frozenset()) -> list[tuple[int, str, str, str]]:
    """(task, path as written, problem, fix) for created paths the layout or naming rules refuse."""
    seen_dirs = _seed_dirs(cfg, files)
    out: list[tuple[int, str, str, str]] = []
    for task, path, proj in _creates(cfg, plan_text, files, repo, tasks, skip):
        app = _plan_app(cfg, proj)
        if app is None:
            continue
        rules = STACKS[app.stack]
        if rules.db_project:
            continue
        rel = proj if app.path == "." else proj[len(app.path) + 1:]
        if in_migrations(rel, app.migrations) or not rel.endswith(rules.exts):
            continue
        for v in path_violations(app, rules, rel, seen_dirs):
            out.append((task, path, v.problem, v.fix))
    return out


def unregistered(cfg, plan_text: str, files: FileSource, repo: str | None = None,
                 tasks: set[int] | None = None) -> list[str]:
    """Created code paths that no registered app holds."""
    out: list[str] = []
    seen: set[str] = set()
    for _, path, proj in _creates(cfg, plan_text, files, repo, tasks):
        if _plan_app(cfg, proj) is None and path.endswith(_CODE_EXTS) and path not in seen:
            seen.add(path)
            out.append(path)
    return out
