"""Counts over a diff and over source text: test definitions, assertions, duplicate and hidden tests (pure).

Stdlib only: copied alone into the image next to gate_job.py.
"""
import ast
import fnmatch
import re
from pathlib import PurePosixPath


_TEST_PATTERNS = (
    re.compile(r"^\s*(async\s+)?def\s+test\w*\s*\("),
    re.compile(r"^\s*(test|it)(\.\w+)?\s*\("),
    re.compile(r"^func\s+Test\w*\s*\("),
    re.compile(r"^\s*\[(Fact|Theory|Test|TestMethod|TestCase)\b"),
)
_ASSERT_PATTERNS = (
    re.compile(r"^\s*assert\b"),
    re.compile(r"\bself\.assert\w*\s*\("),
    re.compile(r"\bpytest\.raises\s*\("),
    re.compile(r"\bexpect\s*\("),
    re.compile(r"\bassert(\.\w+)?\s*\("),
    re.compile(r"\bt\.(Error|Errorf|Fatal|Fatalf)\s*\("),
    re.compile(r"\b(require|assert)\.\w+\s*\("),
    re.compile(r"\bAssert\.\w+\s*\("),
)
_TEST_FILE_GLOBS = ("test_*.py", "*_test.py", "*_test.go", "*.test.mjs", "*.test.js",
                    "*.test.ts", "*.test.tsx", "*Tests.cs")


def _matches_test_glob(path: str) -> bool:
    name = PurePosixPath(path).name
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in _TEST_FILE_GLOBS)


def _is_test_file(path: str | None) -> bool:
    if not path:
        return False
    parts = PurePosixPath(path).parts
    if "tests" in parts or "test" in parts:
        return True
    return _matches_test_glob(path)


def _body_key(fn) -> str:
    body = list(fn.body)
    if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        body = body[1:]
    return ast.dump(ast.Module(body=body, type_ignores=[]))


def _test_nodes(text: str) -> list[tuple[str, object]]:
    """(qualified name, node) for every `test_*` function, module-level bare and class members qualified,
    in file order within each scope. Unparsable text yields []."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    scopes = [("", [n for n in tree.body if isinstance(n, funcs)])]
    scopes += [(f"{c.name}.", [n for n in c.body if isinstance(n, funcs)])
               for c in tree.body if isinstance(c, ast.ClassDef)]
    return [(prefix + node.name, node) for prefix, nodes in scopes for node in nodes
            if node.name.startswith("test_")]


def _test_names(text: str) -> set[str]:
    """Every qualified `test_*` name in the text; unparsable yields empty."""
    return {name for name, _ in _test_nodes(text)}


def _main_guard(node):
    """The comparison operator (`ast.Eq`, `ast.NotEq`) of an `if __name__ <op> ...:` node, else None."""
    if (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__"
            and isinstance(node.test.ops[0], (ast.Eq, ast.NotEq))):
        return type(node.test.ops[0])
    return None


def hidden_tests(text: str) -> list[tuple[str, int]]:
    """(name, line) of every `test*` def pytest cannot collect: nested in a function, in a nested class, or
    under `if __name__ == ...:`. Other module-level `if`/`for`/`while`/`with`/`try` blocks run on import, so
    they count as the module body, and so do those in the body of a module-level class. Unparsable text yields []."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    found = []

    def hide(roots) -> None:
        for root in roots:
            found.extend(n for n in ast.walk(root) if isinstance(n, funcs) and n.name.startswith("test"))

    def scan(body, in_class=False) -> None:
        for node in body:
            if isinstance(node, funcs):
                hide(node.body)                   # the def itself is collected; anything inside is not
            elif isinstance(node, ast.ClassDef):
                if in_class:
                    hide([node])                  # a nested class is not collected
                else:
                    scan(node.body, True)         # the class body runs like the module body
            elif (guard := _main_guard(node)) is not None:
                if guard is ast.Eq:
                    scan(node.orelse, in_class)   # the else branch runs on import
                    hide(node.body)
                else:
                    scan(node.body, in_class)     # `!=`: the body runs on import, the else only as a script
                    hide(node.orelse)
            elif isinstance(node, ast.Match):
                for case in node.cases:
                    scan(case.body, in_class)
            elif isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try,
                                   *([ast.TryStar] if hasattr(ast, "TryStar") else []))):
                scan(node.body, in_class)
                scan(getattr(node, "orelse", []), in_class)
                scan(getattr(node, "finalbody", []), in_class)
                for handler in getattr(node, "handlers", []):
                    scan(handler.body, in_class)
            else:
                hide([node])

    scan(tree.body)
    return [(n.name, n.lineno) for n in sorted(found, key=lambda n: n.lineno)]


def duplicate_tests(text: str) -> list[tuple[str, str]]:
    """Pairs (later, earlier) of qualified test names (`Class.test_x`; module-level: bare) with equal bodies
    within the same class or among module-level tests, in file order. Unparsable files yield []."""
    pairs: list[tuple[str, str, int]] = []
    seen: dict[tuple[str, str], str] = {}
    for name, node in _test_nodes(text):
        scope = name.rsplit(".", 1)[0] if "." in name else ""
        key = (scope, _body_key(node))
        if key in seen:
            pairs.append((name, seen[key], node.lineno))
        else:
            seen[key] = name
    pairs.sort(key=lambda p: p[2])
    return [(later, earlier) for later, earlier, _ in pairs]


def count_tests(diff_text: str) -> list[dict]:
    """Per-file test-definition and assertion counts from a unified diff; only files with a change, sorted by path."""
    removed: dict[str, int] = {}
    added: dict[str, int] = {}
    asserts_removed: dict[str, int] = {}
    asserts_added: dict[str, int] = {}
    old_path: str | None = None
    new_path: str | None = None

    def header(path: str) -> str | None:
        return None if path == "/dev/null" else path

    in_hunk = False
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            in_hunk = False
            continue
        if line.startswith("@@"):
            in_hunk = True
            continue
        if not in_hunk:
            if line.startswith("--- "):
                rest = line[4:].strip()
                old_path = header(rest[2:] if rest.startswith("a/") else rest)
                new_path = None
                continue
            if line.startswith("+++ "):
                rest = line[4:].strip()
                new_path = header(rest[2:] if rest.startswith("b/") else rest)
                continue
        if line.startswith("+") or line.startswith("-"):
            body = line[1:]
            is_assert_line = any(p.search(body) for p in _ASSERT_PATTERNS)
            is_test_def = any(p.search(body) for p in _TEST_PATTERNS)
            if not is_test_def and not is_assert_line:
                continue
            if line.startswith("-") and _is_test_file(old_path):
                if is_test_def:
                    removed[old_path] = removed.get(old_path, 0) + 1
                if is_assert_line:
                    asserts_removed[old_path] = asserts_removed.get(old_path, 0) + 1
            elif line.startswith("+") and _is_test_file(new_path):
                if is_test_def:
                    added[new_path] = added.get(new_path, 0) + 1
                if is_assert_line:
                    asserts_added[new_path] = asserts_added.get(new_path, 0) + 1
    paths = sorted(set(removed) | set(added) | set(asserts_removed) | set(asserts_added))
    return [{"path": p, "removed": removed.get(p, 0), "added": added.get(p, 0),
             "asserts_removed": asserts_removed.get(p, 0),
             "asserts_added": asserts_added.get(p, 0)} for p in paths]


_LOCKFILE_NAMES = {"go.sum", "package-lock.json", "pnpm-lock.yaml", "uv.lock", "yarn.lock", "Cargo.lock",
                   "poetry.lock"}
_SHORTCUT = re.compile(r"^(#|//).*\bshortcut:")


def _is_comment(body: str) -> bool:
    text = body.strip()
    return (text.startswith(("//", '"""', "'''")) or (text.startswith("#") and not text.startswith("#!")))


def count_comments(diff_text: str) -> dict:
    """Comment, docstring and `shortcut:` marker lines removed and added by a unified diff, in total and per path
    (`files`); a comment line starts with `#` (not `#!`), `//` or a docstring quote. Lockfiles are skipped."""
    keys = ("comments_removed", "comments_added", "shortcuts_removed", "shortcuts_added")
    files: dict[str, dict] = {}
    old_path = new_path = None
    in_hunk = False
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            in_hunk = False
            continue
        if line.startswith("@@"):
            in_hunk = True
            continue
        if not in_hunk and line.startswith(("--- ", "+++ ")):
            rest = line[4:].strip()
            path = None if rest == "/dev/null" else rest[2:] if rest[:2] in ("a/", "b/") else rest
            if line.startswith("---"):
                old_path, new_path = path, None
            else:
                new_path = path
            continue
        if not line.startswith(("+", "-")):
            continue
        removed = line.startswith("-")
        path = old_path if removed else new_path
        body = line[1:]
        if not path or PurePosixPath(path).name in _LOCKFILE_NAMES or not _is_comment(body):
            continue
        row = files.setdefault(path, dict.fromkeys(keys, 0))
        side = "removed" if removed else "added"
        row[f"comments_{side}"] += 1
        if _SHORTCUT.match(body.strip()):
            row[f"shortcuts_{side}"] += 1
    return {**{k: sum(r[k] for r in files.values()) for k in keys}, "files": dict(sorted(files.items()))}
