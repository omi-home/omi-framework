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

from omi_skills.shared.domain.config import App
from omi_skills.shared.ports import FileSource
from ..domain import mirror
from ..domain.layout import (
    CODE_SUFFIXES, MISNAMED_FIX, flat_fix, is_flat, is_test_file, mirror_fix, misnamed_test, packages, test_stem,
)
from ..domain.plan_paths import PLAN_STACKS, missing_test, path_finding
from ..domain.place import PY_LAYERS, place_of, script_dirs_of

_TASK = re.compile(r"^### Task (\d+):\s*(.+?)\s*$")
_HEADING = re.compile(r"^#{1,3} ")
_FILES_BULLET = re.compile(r"^[-*]\s+(Create|Modify|Test|Unaffected):\s*(.*)$")
_NO_TEST = re.compile(r"\(no test:\s*[^)\s][^)]*\)", re.IGNORECASE)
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
    """Backticked paths of a Files bullet up to its first sentence end, skipping text inside (...), and dropping a
    `:12,40` line suffix (copied from omi-board). A span with a space is a path only when it stands in the path
    list: it is the bullet's first span, or only whitespace, commas, the word `and` and `(...)` groups stand
    between it and the previous path; after any other text it is prose and is skipped, while a span without a
    space keeps today's rule."""
    out, depth, i, seen, first = [], 0, 0, "", True
    while i < len(rest):
        ch = rest[i]
        if ch == "`":
            end = rest.find("`", i + 1)
            if end < 0:
                break
            span = rest[i + 1:end].strip()
            if depth == 0:
                if span and " " not in span:
                    out.append(_LINE_SUFFIX.sub("", span))
                    seen, first = "", False
                elif span and (first or _separators_only(seen)):
                    out.append(_LINE_SUFFIX.sub("", span))
                    seen, first = "", False
                else:
                    seen += "x"   # a skipped prose span is prose: a spaced span after it is not a path
            first = first and depth > 0
            i = end + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif ch == "." and depth == 0 and rest[i + 1:i + 2] in ("", " ", "\t"):
            break   # the path list ended; what follows is prose, whose `code` is not a file
        elif depth == 0:
            seen += ch
        i += 1
    return out


def _separators_only(text: str) -> bool:
    """Only whitespace, commas and the word `and` — the text at depth 0 between the previous path and a span;
    `(...)` groups never reach it, as the loop only collects text at depth 0."""
    return bool(text) and not re.sub(r"\band\b", " ", text).strip(" ,\t")


def _parse_creates(plan_text: str) -> list[tuple[int, str, bool]]:
    """(task number, created path, has a `(no test: <reason>)` note) for every `- Create:`
    in a task's **Files:** block. The note covers every path of its bullet."""
    found: list[tuple[int, str, bool]] = []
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
            noted = bool(_NO_TEST.search(bullet.group(2)))
            for path in _paths(bullet.group(2)):
                found.append((task, path, noted))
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


def _walks_for(cfg, created_paths: list[str], files: FileSource, repo: str | None = None, apps=None):
    """(pkg_map, walk of each app): one file walk per app, hoisted out of the finding loop.

    pkg_map maps a package name to its project-relative folder (from walked files,
    cfg.ignore honoured, plus packages the plan itself creates). Walks are keyed by
    (app.path, app.stack); `apps` (configured + synthetic) is built once by the caller.
    Walks are app-relative paths from the injected FileSource.
    """
    pkg_map: dict[str, str] = {}
    walks = {}
    if apps is None:
        apps = list(cfg.apps) + _synth_apps(cfg, created_paths, repo)
    for app in apps:
        if app.stack not in ("plugin", "python"):
            continue
        rels = files.files(cfg, app, CODE_SUFFIXES)
        walks[(app.path, app.stack)] = rels
        found = packages(app.stack, rels)
        if app.stack == "plugin":
            found = {name: app.project_path(folder) for name, folder in found.items()}
        pkg_map.update(found)
    for proj in created_paths:
        parts = [p for p in proj.split("/") if p]
        if "scripts" in parts:
            i = parts.index("scripts")
            if i + 1 < len(parts) and not parts[i + 1].endswith(".py"):
                pkg_map.setdefault(parts[i + 1], "/".join(parts[: i + 2]))
    return pkg_map, walks


def _app_for(cfg, proj_path: str, repo: str | None = None):
    """The app whose tree holds proj_path (longest matching path prefix), or None.
    Fallback (Ruling): a synthetic repo-rooted app of the stack the path shape
    implies (scripts/<pkg>/ = plugin, src/ = python), so a plan creating files
    in a tree no configured app declares is still checked; its files are walked
    through the injected FileSource (IGNORED_DIRS + cfg.ignore pruning), never an
    unpruned scan."""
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


def _plan_app(cfg, proj_path: str):
    """The go, react or nextjs app holding proj_path (longest path prefix), or None."""
    best = None
    for app in cfg.apps:
        if app.stack in PLAN_STACKS and (app.path == "." or proj_path.startswith(app.path + "/")):
            if best is None or len(app.path) > len(best.path):
                best = app
    return best


def _app_rel(app, proj_path: str) -> str:
    if app.path == ".":
        return proj_path
    return proj_path[len(app.path) + 1:]


def check_plan(cfg, plan_text: str, files: FileSource, repo: str | None = None,
               tasks: set[int] | None = None,
               declared_only: bool = False) -> list[tuple[int, str, str, str]]:
    """(task number, path, problem, fix) per `Create:` path outside the layout.

    `repo` is the plan's repo folder (workspace-relative); created paths are
    repo-relative and are joined with it before apps are matched. `tasks`
    limits the check to those task numbers (a multi-repo plan is checked once
    per repo, with that repo's tasks). Findings report the path as written.
    """
    creates = _parse_creates(plan_text)
    prefix = f"{repo.rstrip('/')}/" if repo else ""
    joined = [(task, path, prefix + path) for task, path, _ in creates]
    noted_paths = {prefix + path for _, path, noted in creates if noted}
    created_proj = {proj for _, _, proj in joined}
    created_paths = [proj for _, _, proj in joined]
    # Configured + synthetic apps built once; one file walk per app, hoisted out of the loop.
    apps = list(cfg.apps) + _synth_apps(cfg, created_paths, repo)
    pkg_map, walks = _walks_for(cfg, created_paths, files, repo, apps)
    # Per-app package and script dirs by project path (`<plugin>/scripts/<dir>`), keyed
    # by (path, stack): a package folder holds __init__.py; a script folder (jobs/) does
    # not. A folder the plan creates under scripts/ counts as a package for its own
    # files (fix-1 #3) — recognised in the loop below, not via the global `packages`
    # map, which also carries disk folders.
    pkg_dirs: dict[tuple[str, str], set[str]] = {}
    script_dirs: dict[tuple[str, str], set[str]] = {}
    for a in apps:
        if a.stack != "plugin":
            continue
        rels = walks.get((a.path, a.stack), [])
        proj_rels = [a.project_path(r) for r in rels]
        # A package folder is found by path: it holds __init__.py on disk or in the plan's
        # created paths. A bare folder name would make plugin B's scripts/jobs/ a package
        # because plugin A has a jobs/ package.
        inits = [p for p in proj_rels + created_paths if p.rsplit("/", 1)[-1] == "__init__.py"]
        pkg_dirs[(a.path, a.stack)] = script_dirs_of(inits)
        # Script dirs are the folders under scripts/ the walk saw on disk that are not
        # packages. A created folder not on disk is not a script dir (fix-1 #3);
        # one the plan also creates __init__.py for is a package (in pkg_dirs).
        script_dirs[(a.path, a.stack)] = script_dirs_of(proj_rels) - pkg_dirs[(a.path, a.stack)]
    out: list[tuple[int, str, str, str]] = []
    for task, path, proj in joined:
        if tasks is not None and task not in tasks:
            continue   # another repo's task: that repo's invocation checks it
        app = _app_for(cfg, proj, repo)
        stack_app = _plan_app(cfg, proj)
        # A Python file never goes to a stack app: a plugin's scripts/ or tests/ inside a Go
        # or web repo is still checked as a plugin. Otherwise a longer path, or a synthetic
        # app of the same path, loses to the stack app.
        if declared_only and (stack_app is None or stack_app.layers is None):
            # architecture is off: only an app that declared its layers is checked by its
            # table; a python/plugin path in such an app goes to no rule here either.
            continue
        if (stack_app is not None and not proj.endswith(".py")
                and (app is None or app not in cfg.apps or len(stack_app.path) > len(app.path))):
            rel = _app_rel(stack_app, proj)
            repo_dir = repo.rstrip("/") if repo else ""
            app_in_repo = stack_app.path.removeprefix(repo_dir).strip("/") if repo_dir else stack_app.path
            found = path_finding(stack_app.stack, rel,
                                  lambda r: stack_app.project_path(r) in created_proj
                                  or files.exists(cfg.root / stack_app.project_path(r)),
                                  "" if app_in_repo in ("", ".") else app_in_repo + "/",
                                  proj in noted_paths, stack_app.layers)
            if found is not None:
                out.append((task, path, *found))
            continue
        if app is None or declared_only:
            continue
        rel = _app_rel(app, proj)
        known: set[str] = set()
        sp = rel.split("/")
        if "scripts" in sp:
            si = sp.index("scripts")
            if si + 1 < len(sp):
                folder = sp[si + 1]
                pp = proj.split("/")
                pkg_dir = "/".join(pp[:pp.index("scripts") + 2])
                direct = len(sp) == si + 3   # scripts/<folder>/<file>: a script run by path
                if (pkg_dir in pkg_dirs.get((app.path, app.stack), set())
                        or pkg_dir not in script_dirs.get((app.path, app.stack), set())
                        or not direct):
                    known.add(folder)   # plan-created folder: a package for its own files
        if misnamed_test(rel):
            out.append((task, path, "source file named like a test: mirror",
                        MISNAMED_FIX))
            continue
        place = place_of(rel, app.stack, known)
        if place is not None:
            if rel.endswith(CODE_SUFFIXES) and is_flat(app.stack, rel, place):
                out.append((task, path,
                            f"{place.feature or 'package'} file outside a layer folder: flat",
                            flat_fix(rel, place)))
            elif (rel.endswith(".py") and place.layer in PY_LAYERS and proj not in noted_paths
                  and rel.rsplit("/", 1)[-1] not in mirror.NO_TEST_SOURCES and not is_test_file(rel)):
                probe = proj if app.stack == "plugin" else rel
                want = mirror.expected_test(probe, app.stack, pkg_map)
                want_proj = want if app.stack == "plugin" else app.project_path(want)
                if want_proj not in created_proj and not files.exists(cfg.root / want_proj):
                    out.append((task, path, *missing_test(want_proj.removeprefix(prefix))))
            continue
        probe = proj if app.stack == "plugin" else rel
        expecteds = mirror.expected_sources(probe, app.stack, pkg_map)
        if app.stack == "python":
            expecteds = [app.project_path(e) for e in expecteds]
        if not expecteds:
            continue
        if any(e in created_proj or files.exists(cfg.root / e) for e in expecteds):
            continue
        expected_proj = ", ".join(expecteds)
        stem = test_stem(rel)
        existing = walks.get((app.path, app.stack), [])
        existing_proj = [app.project_path(r) for r in existing]
        candidates = [c for c in (created_proj | set(existing_proj))
                      if not is_test_file(c)
                      and (c.rsplit("/", 1)[-1][:-3] if c.endswith(".py")
                           else c.rsplit("/", 1)[-1].rsplit(".", 1)[0]) == stem]
        out.append((task, path,
                    f"test does not mirror an existing module (expected {expected_proj}): mirror",
                    mirror_fix(stem, candidates, app, pkg_map, proj)))
    return out
