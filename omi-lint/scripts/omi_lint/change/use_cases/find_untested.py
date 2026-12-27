"""Name the change's added lines that a coverage report counts as never run."""
import re
from collections.abc import Callable
from functools import cache
from pathlib import PurePosixPath

from omi_lint.change.domain.coverage import added_lines
from omi_lint.change.domain.diff_counts import is_test_file
from omi_lint.change.ports import ChangeSource
from omi_lint.shared.domain.violation import Violation

_FIX = "add a test that runs it, or tell the reviewer why none can"
_MODULE = re.compile(r'^\s*module\s+"?([^\s"]+)', re.M)
_ABSOLUTE = re.compile(r"/|[A-Za-z]:/")


def _go_name(path: str, head_text: Callable[[str], str]) -> str | None:
    """`<module>/<path below go.mod>`, with the nearest go.mod at or above the file."""
    for folder in PurePosixPath(path).parents:
        go_mod = head_text(str(folder / "go.mod"))
        if go_mod:
            module = _MODULE.search(go_mod)
            return f"{module[1]}/{PurePosixPath(path).relative_to(folder)}" if module else None
    return None


def _counts(path: str, app_path: str, coverage: dict,
            head_text: Callable[[str], str]) -> dict[int, int]:
    """The coverage entry of a repo-relative path, or {} when the report does not name it."""
    names = [path[len(app_path):].lstrip("/"), path]
    if path.endswith(".go"):
        names.insert(0, _go_name(path, head_text))
    for name in names:
        if name in coverage:
            return coverage[name]
    absolute = [name for name in coverage if _ABSOLUTE.match(name) and name.endswith("/" + path)]
    # The shortest: a longer one is a file of the same path deeper in the repo.
    return coverage[min(absolute, key=len)] if absolute else {}


def _places(lines: list[int]) -> list[tuple[int, int]]:
    """(first, last) of each run of neighbouring lines."""
    places: list[tuple[int, int]] = []
    for line in lines:
        if places and places[-1][1] == line - 1:
            places[-1] = (places[-1][0], line)
        else:
            places.append((line, line))
    return places


def find_untested(app_path: str, coverage: dict, source: ChangeSource) -> list[Violation]:
    """`app_path` is repo-relative, "" for the repo itself. A line the report does not name is no finding."""
    # A report written on Windows may hold `src\a.ts`.
    coverage = {name.replace("\\", "/").removeprefix("./"): counts for name, counts in coverage.items()}
    added = added_lines(source.diff())
    head_text = cache(source.head_text)  # each read starts git, and files share their go.mod
    found = []
    for path in source.changed():
        if path not in added or is_test_file(path) or (app_path and not path.startswith(app_path + "/")):
            continue
        counts = _counts(path, app_path, coverage, head_text)
        for first, last in _places([line for line in added[path] if counts.get(line) == 0]):
            where = f"line {first}" if first == last else f"lines {first}-{last}"
            found.append(Violation("untested-lines", path, first, f"no test runs {where}", _FIX))
    return found
