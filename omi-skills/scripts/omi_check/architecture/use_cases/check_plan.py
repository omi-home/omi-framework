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
from ..domain.place import packages_of, place_of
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


def _walks_for(cfg, created_paths: list[str], repo: str | None = None, apps=None):
    """(packages, walk of each app): one file walk per app, hoisted out of the finding loop.

    packages maps a package name to its project-relative folder (from walked files,
    cfg.ignore honoured, plus packages the plan itself creates). Walks are keyed by
    (app.path, app.stack); `apps` (configured + synthetic) is built once by the caller.
    A folder under scripts/ that a walk sees but never marks with __init__.py (jobs/)
    is a script folder, not a package — it is not added from created paths either.
    """
    packages: dict[str, str] = {}
    walks = {}
    if apps is None:
        apps = list(cfg.apps) + _synth_apps(cfg, created_paths, repo)
    for app in apps:
        if app.stack not in ("plugin", "python"):
            continue
        rels = sorted(iter_files(cfg, app, (".py", ".js", ".mjs")))
        walks[(app.path, app.stack)] = rels
        found = _packages(app.stack, rels)
        if app.stack == "plugin":
            found = {name: app.project_path(folder) for name, folder in found.items()}
        packages.update(found)
    for proj in created_paths:
        parts = [p for p in proj.split("/") if p]
        if "scripts" in parts:
            i = parts.index("scripts")
            if i + 1 < len(parts) and not parts[i + 1].endswith(".py"):
                packages.setdefault(parts[i + 1], "/".join(parts[: i + 2]))
    return packages, walks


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
    created_paths = [proj for _, _, proj in joined]
    # Configured + synthetic apps built once; one file walk per app, hoisted out of the loop.
    apps = list(cfg.apps) + _synth_apps(cfg, created_paths, repo)
    packages, walks = _walks_for(cfg, created_paths, repo, apps)
    # Package names from each app's walk (a folder under scripts/ with __init__.py), keyed
    # by (path, stack). A folder the plan creates under scripts/ counts as a package for
    # its own files (fix-1 #3) — recognised in the loop below, not via the global
    # `packages` map, which also carries disk folders (a script folder such as jobs/
    # already on disk without __init__.py is never a package).
    pkg_by_app: dict[tuple[str, str], set[str]] = {}
    for a in apps:
        if a.stack != "plugin":
            continue
        rels = walks.get((a.path, a.stack), [])
        names = packages_of(rels) | packages_of([a.project_path(r) for r in rels])
        # A package the plan creates (its __init__.py is a created path) counts too.
        names |= packages_of(created_paths)
        pkg_by_app[(a.path, a.stack)] = names
    # Folders under scripts/ the walks saw on disk, per app: an existing folder the
    # walk never marked with __init__.py is a script folder (jobs/), not a package.
    script_folders: dict[tuple[str, str], set[str]] = {}
    for a in apps:
        if a.stack != "plugin":
            continue
        rels = walks.get((a.path, a.stack), [])
        seen: set[str] = set()
        for r in rels:
            pp = r.split("/")
            if "scripts" in pp:
                si = pp.index("scripts")
                if si + 1 < len(pp):
                    seen.add(pp[si + 1])
        script_folders[(a.path, a.stack)] = seen - pkg_by_app.get((a.path, a.stack), set())
    out: list[tuple[int, str, str, str]] = []
    for task, path, proj in joined:
        if tasks is not None and task not in tasks:
            continue   # another repo's task: that repo's invocation checks it
        app = _app_for(cfg, proj, repo)
        if app is None:
            continue
        rel = _app_rel(app, proj)
        known = set(pkg_by_app.get((app.path, app.stack), set()))
        sp = rel.split("/")
        if "scripts" in sp:
            si = sp.index("scripts")
            if si + 1 < len(sp):
                folder = sp[si + 1]
                direct = len(sp) == si + 3   # scripts/<folder>/<file>: a script run by path
                if folder not in script_folders.get((app.path, app.stack), set()) or not direct:
                    known.add(folder)   # plan-created folder: a package for its own files
        place = place_of(rel, app.stack, known)
        if place is not None:
            if _is_flat(app.stack, rel, place):
                out.append((task, path,
                            f"{place.feature or 'package'} file outside a layer folder: flat",
                            _flat_fix(rel, place)))
            continue
        probe = proj if app.stack == "plugin" else rel
        expecteds = mirror.expected_sources(probe, app.stack, packages)
        if not expecteds:
            continue
        if any(e in created_proj for e in expecteds):
            continue
        if app.stack == "plugin":
            if any((cfg.root / e).is_file() for e in expecteds):
                continue
            expected_proj = ", ".join(expecteds)
        else:
            if any((cfg.root / app.project_path(e)).is_file() for e in expecteds):
                continue
            expected_proj = ", ".join(app.project_path(e) for e in expecteds)
        stem = _test_stem(rel)
        existing = walks.get((app.path, app.stack), [])
        existing_proj = [app.project_path(r) for r in existing]
        candidates = [c for c in (created_proj | set(existing_proj))
                      if not _is_test_file(c)
                      and (c.rsplit("/", 1)[-1][:-3] if c.endswith(".py")
                           else c.rsplit("/", 1)[-1].rsplit(".", 1)[0]) == stem]
        out.append((task, path,
                    f"test does not mirror an existing module (expected {expected_proj}): mirror",
                    _mirror_fix(stem, candidates, app, packages)))
    return out
