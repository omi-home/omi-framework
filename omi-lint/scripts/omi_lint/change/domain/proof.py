"""A report's `Proof:` lines, read as the file and lines a proof names and the tests it names (pure)."""
import re
from dataclasses import dataclass

_LINE = re.compile(r"^Proof:\s*`?(?P<path>.+?):(?P<lines>\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*)`?\s+(?P<rest>.+)$")
_NONE = re.compile(r"^Proof:\s*none\s+\(.*\)\s*$")
_TEST = re.compile(r"(?<![A-Za-z0-9_])test_[A-Za-z0-9_]+(?![A-Za-z0-9_/]|[.][A-Za-z])")

# Their test names are free text (vitest, node:test), so none is looked up.
_FREE_TEXT = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue")


@dataclass(frozen=True)
class Proof:
    report_line: int
    path: str
    lines: tuple[int, ...]
    tests: tuple[str, ...]
    spans: tuple[tuple[int, int], ...]


def _lines(spec: str) -> tuple[int, ...]:
    """`3,7-9` as (3, 7, 9): a range gives its first and last line."""
    return tuple(int(n) for part in spec.split(",") for n in dict.fromkeys(part.split("-")))


def _spans(spec: str) -> tuple[tuple[int, int], ...]:
    """`3,7-9` as ((3, 3), (7, 9)): one pair per part of the line list."""
    spans = []
    for part in spec.split(","):
        ends = [int(n) for n in part.split("-")]
        spans.append((ends[0], ends[-1]))
    return tuple(spans)


def _tests(after: str) -> tuple[str, ...]:
    body = after.split(" failed", 1)[0]
    found: list[tuple[int, str]] = [(m.start(), m.group()) for m in _TEST.finditer(body)]
    for m in re.finditer(r"(?<![A-Za-z0-9_/])Test[A-Z][A-Za-z0-9_]*", body):
        if body[m.end():m.end() + 2] != "::":
            found.append((m.start(), m.group()))
    found.sort()
    return tuple(name for _, name in found)


def parse_proofs(report: str) -> tuple[list[Proof], list[int]]:
    """The proofs and the report lines of `Proof:` lines that do not have the form."""
    proofs: list[Proof] = []
    malformed: list[int] = []
    for number, text in enumerate(report.splitlines(), 1):
        if not text.startswith("Proof:"):
            continue
        if _NONE.match(text):
            continue
        m = _LINE.match(text)
        if not m or " -> " not in m.group("rest"):
            malformed.append(number)
            continue
        after = m.group("rest").rsplit(" -> ", 1)[1]
        proofs.append(Proof(report_line=number, path=m.group("path"), lines=_lines(m.group("lines")),
                            tests=() if m.group("path").endswith(_FREE_TEXT) else _tests(after),
                            spans=_spans(m.group("lines"))))
    return proofs, malformed
