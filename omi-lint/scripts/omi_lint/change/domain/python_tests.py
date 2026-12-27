"""Duplicate and hidden tests in Python test source (pure)."""
import ast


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


def test_names(text: str) -> set[str]:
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


def new_duplicates(base: str, head: str) -> list[tuple[str, str]]:
    """(test, copy of) for each duplicate a file's `head` text adds over its `base` text, sorted by test."""
    branch_pairs = duplicate_tests(head)
    base_pairs = duplicate_tests(base)
    # Only when the branch has more pairs; report tests not already in a duplicate group on the base.
    # Prefer the pair member absent from every base test name (a copy inserted above a base test would
    # otherwise be reported as the base test); fall back to the current choice.
    in_base = {name for pair in base_pairs for name in pair}
    on_base = test_names(base)
    reported: dict[str, str] = {}
    for later, earlier in branch_pairs if len(branch_pairs) > len(base_pairs) else []:
        fresh = [(t, o) for t, o in ((later, earlier), (earlier, later)) if t not in in_base]
        if not fresh:
            continue
        novel = [(t, o) for t, o in fresh if t not in on_base]
        chosen = novel[0] if novel else fresh[0]
        reported.setdefault(*chosen)
    return sorted(reported.items())


def new_hidden(base: str, head: str) -> list[tuple[str, int]]:
    """(name, line) of each hidden test in a file's `head` text whose name is not hidden in its `base` text."""
    on_base = {name for name, _ in hidden_tests(base)}
    return [(name, line) for name, line in hidden_tests(head) if name not in on_base]
