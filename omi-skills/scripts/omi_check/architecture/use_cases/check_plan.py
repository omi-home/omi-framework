"""check_plan: a plan may only create files inside the architecture layout.

Reads the plan's `Create:` lines exactly as omi-board's plan import does
(only inside a task's `**Files:**` block; patterns copied — omi-skills cannot
import omi-board) and returns (task, path, problem, fix) for each created
source path that would be `flat` and each created test path whose expected
source is neither on disk nor created by the same plan. Plan paths are
repo-relative: `repo` prefixes them before apps are matched. The
`skills.architecture` flag gates nothing here; cli.py gates.
"""
import re

from ...config import App
from ...walk import iter_files
from ..domain import mirror
from ..domain.place import place_of
from .check_tree import _flat_fix, _is_flat, _is_test_file, _mirror_fix, _packages, _test_stem

_TASK = re.compile(r"^### Task (\d+):\s*(.+?)\s*$")
_HEADING = re.compile(r"^#{1,3} ")
_FILES_BULLET = re.compile(r"^[-*]\s+(Create|Modify|Test|Unaffected):\s*(.*)$")
_LINE_SUFFIX = re.compile(r":[0-9][0-9,\-–]*$")


def _unfenced(lines):
    """Yield (line, inside_fence) so examples in ``` blocks are never read as plan metadata."""
    fenced = False
    for line in lines:
        if line.lstrip().startswith("```"):
            fenced = not fenced
            yield line, True
        else:
            yield line, fenced


def _paths(rest: str) -> list[str]:
    """Backticked paths of a Files bullet up to its first sentence end, skipping text inside (...)
    and spans with spaces, and dropping a `:12,40` line suffix (copied from omi-board)."""
    out, depth, i = [], 0, 0
    while i < len(rest):
        ch = rest[i]
        if ch == "`":
            end = rest.find("`", i + 1)
            if end < 0:
                break
            span = rest[i + 1:end].strip()
            if depth == 0 and span and " " not in span:
                out.append(_LINE_SUFFIX.sub("", span))
            i = end + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif ch == "." and depth == 0 and rest[i + 1:i + 2] in ("", " ", "\t"):
            break   # the path list ended; what follows is prose, whose `code` is not a file
        i += 1
    return out


def _parse_creates(plan_text: str) -> list[tuple[int, str]]:
    """(task number, created path) for every `- Create:` in a task's **Files:** block."""
    found: list[tuple[int, str]] = []
    task = 0
    in_task = False
    in_files = False
    for line, fenced in _unfenced(plan_text.lstrip("\ufeff").splitlines()):
        if fenced:
            in_files = False
            continue
        if _HEADING.match(line):
            in_files = False
            if m := _TASK.match(line):
                task, in_task = int(m.group(1)), True
            else:
                in_task = False
            continue
        if not in_task:
            continue
        stripped = line.strip()
        if stripped.startswith("**Files:**"):
            in_files = True
            continue
        if not in_files:
            continue
        bullet = _FILES_BULLET.match(stripped)
        if bullet and bullet.group(1) == "Create":
            for path in _paths(bullet.group(2)):
                found.append((task, path))
            continue
        if line[:1].isspace() and not bullet:
            continue   # an indented continuation of a bullet
        in_files = False
    return found


def _synth_apps(cfg, created_paths: list[str], repo: str | None) -> list:
    """Synthetic apps for repo trees the plan touches but no configured app declares."""
    out = []
    for proj in created_paths:
        synth = _app_for(cfg, proj, repo)
        if synth is not None and synth not in cfg.apps and synth not in out:
            out.append(synth)
    return out


def _packages_for(cfg, created_paths: list[str], repo: str | None = None) -> dict[str, str]:
    """Package name -> project-relative folder, from walked files (cfg.ignore honoured)
    plus the packages the plan itself creates."""
    packages: dict[str, str] = {}
    apps = list(cfg.apps) + _synth_apps(cfg, created_paths, repo)
    for app in apps:
        if app.stack not in ("plugin", "python"):
            continue
        rels = sorted(iter_files(cfg, app, (".py", ".js", ".mjs")))
        found = _packages(app.stack, rels)
        if app.stack == "plugin":
            found = {name: app.project_path(folder) for name, folder in found.items()}
        packages.update(found)
    for proj in created_paths:
        parts = [p for p in proj.split("/") if p]
        if len(parts) >= 3 and parts[-2] == "scripts":
            packages.setdefault(parts[-1], "/".join(parts[:-1]))
        elif "scripts" in parts:
            i = parts.index("scripts")
            if i + 1 < len(parts) and not parts[i + 1].endswith(".py"):
                packages.setdefault(parts[i + 1], "/".join(parts[: i + 2]))
    return packages


def _app_for(cfg, proj_path: str, repo: str | None = None):
    """The app whose tree holds proj_path (longest matching path prefix), or None.
    Fallback (Ruling): a synthetic repo-rooted app of the stack the path shape
    implies (scripts/<pkg>/ = plugin, src/ = python), so a plan creating files
    in a tree no configured app declares is still checked; its files are walked
    with iter_files (IGNORED_DIRS + cfg.ignore pruning), never an unpruned scan."""
    best = None
    for app in cfg.apps:
        if app.stack not in ("plugin", "python"):
            continue
        if app.path == "." or proj_path == app.path or proj_path.startswith(app.path + "/"):
            if best is None or len(app.path) > len(best.path):
                best = app
    if best is None and repo:
        rel = proj_path[len(repo) + 1:] if proj_path.startswith(repo + "/") else proj_path
        parts = rel.split("/")
        if "scripts" in parts and parts.index("scripts") + 1 < len(parts):
            verbatim = App(repo.rstrip("/"), "plugin")
        elif "tests" in parts or "src" in parts[:1]:
            verbatim = App(repo.rstrip("/"), "plugin" if "tests" in parts else "python")
        else:
            verbatim = None
        if verbatim is not None:
            return verbatim
    return best


def _app_rel(app, proj_path: str) -> str:
    if app.path == ".":
        return proj_path
    return proj_path[len(app.path) + 1:]


def check_plan(cfg, plan_text: str, repo: str | None = None,
               tasks: set[int] | None = None) -> list[tuple[int, str, str, str]]:
    """(task number, path, problem, fix) per `Create:` path outside the layout.

    `repo` is the plan's repo folder (workspace-relative); created paths are
    repo-relative and are joined with it before apps are matched. `tasks`
    limits the check to those task numbers (a multi-repo plan is checked once
    per repo, with that repo's tasks). Findings report the path as written.
    """
    creates = _parse_creates(plan_text)
    prefix = f"{repo.rstrip('/')}/" if repo else ""
    joined = [(task, path, prefix + path) for task, path in creates]
    created_proj = {proj for _, _, proj in joined}
    packages = _packages_for(cfg, [proj for _, _, proj in joined], repo)
    out: list[tuple[int, str, str, str]] = []
    for task, path, proj in joined:
        if tasks is not None and task not in tasks:
            continue   # another repo's task: that repo's invocation checks it
        app = _app_for(cfg, proj, repo)
        if app is None:
            continue
        rel = _app_rel(app, proj)
        place = place_of(rel, app.stack)
        if place is not None:
            if _is_flat(app.stack, rel, place):
                out.append((task, path,
                            f"{place.feature or 'package'} file outside a layer folder: flat",
                            _flat_fix(rel, place)))
            continue
        probe = proj if app.stack == "plugin" else rel
        expected = mirror.expected_source(probe, app.stack, packages)
        if expected is None:
            continue
        expected_proj = expected if app.stack == "plugin" else app.project_path(expected)
        if expected in created_proj or expected_proj in created_proj:
            continue
        if (cfg.root / expected_proj).is_file():
            continue
        stem = _test_stem(rel)
        existing = sorted(iter_files(cfg, app, (".py", ".js", ".mjs")))
        existing_proj = [app.project_path(r) for r in existing]
        candidates = [c for c in (created_proj | set(existing_proj))
                      if not _is_test_file(c)
                      and (c.rsplit("/", 1)[-1][:-3] if c.endswith(".py")
                           else c.rsplit("/", 1)[-1].rsplit(".", 1)[0]) == stem]
        out.append((task, path,
                    f"test does not mirror an existing module (expected {expected_proj}): mirror",
                    _mirror_fix(stem, candidates, app, packages)))
    return out
