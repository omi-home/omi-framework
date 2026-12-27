"""A coverage report and a diff as line numbers (pure)."""
import re

from omi_lint.shared.domain.config import ConfigError

_GO_BLOCK = re.compile(r"(.+):(\d+)\.\d+,(\d+)\.\d+ \d+ (\d+)")
_LCOV_LINE = re.compile(r"DA:(\d+),(\d+)(?:,.*)?")
_HUNK = re.compile(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@")


def _unknown() -> ConfigError:
    return ConfigError("coverage: not a Go coverprofile or lcov file")


def _go_blocks(lines: list[str]):
    for line in lines:
        if not line or line.startswith("mode: "):
            continue
        block = _GO_BLOCK.fullmatch(line)
        if not block:
            raise _unknown()
        name, first, last, count = block.groups()
        yield name, range(int(first), int(last) + 1), int(count)


def _lcov_lines(lines: list[str]):
    name = None
    for line in lines:
        if line.startswith("SF:"):
            name = line[3:]
        elif line.startswith("DA:"):
            hit = _LCOV_LINE.fullmatch(line)
            if not hit or name is None:
                raise _unknown()
            yield name, (int(hit[1]),), int(hit[2])


def parse_coverage(text: str) -> dict[str, dict[int, int]]:
    """File name as written -> line -> highest hit count, of a Go coverprofile or an lcov file."""
    lines = text.splitlines()
    if lines and lines[0].startswith("mode: "):
        hits = _go_blocks(lines)
    elif any(line.startswith("SF:") for line in lines):
        hits = _lcov_lines(lines)
    else:
        raise _unknown()
    files: dict[str, dict[int, int]] = {}
    for name, numbers, count in hits:
        counts = files.setdefault(name, {})
        for number in numbers:
            counts[number] = max(count, counts.get(number, 0))
    return files


def added_lines(diff: str) -> dict[str, list[int]]:
    """Path -> the line numbers a `-U0` diff adds to it; a path without added lines is left out."""
    found: dict[str, list[int]] = {}
    path, in_hunk = "", False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("+++ ") and not in_hunk:
            # git ends a path that holds a space with a tab.
            path = line[4:].rstrip("\t").removeprefix("b/")
        elif hunk := _HUNK.match(line):
            in_hunk = True
            first, count = int(hunk[1]), int(hunk[2] or 1)
            if count:
                found.setdefault(path, []).extend(range(first, first + count))
    return found
