"""Static reachability for e2e CLI calls."""
import ast
from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True)
class _Parser:
    path: tuple[str, ...]


@dataclass(frozen=True)
class _Module:
    path: str


@dataclass(frozen=True)
class _Function:
    module: str
    name: str
    closure: dict | None = None
    node: ast.FunctionDef | ast.AsyncFunctionDef | None = None


def commands(test_text: str) -> list[tuple[str, ...]]:
    try:
        tree = ast.parse(test_text)
    except SyntaxError:
        return []
    found, seen = [], set()

    class Calls(ast.NodeVisitor):
        def visit_Call(self, node):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
            if name in ("run_cli", "run_cli_json") and node.args:
                words = []
                for arg in node.args[1:]:
                    if not isinstance(arg, ast.Constant) or not isinstance(arg.value, str) \
                            or arg.value.startswith("--"):
                        break
                    words.append(arg.value)
                command = tuple(words)
                if command and command not in seen:
                    seen.add(command)
                    found.append(command)
            self.generic_visit(node)

    Calls().visit(tree)
    return found


def _module_name(path: str, package_dir: str) -> str | None:
    prefix = package_dir.rstrip("/") + "/"
    if not path.startswith(prefix) or not path.endswith(".py"):
        return None
    package = package_dir.rstrip("/").rsplit("/", 1)[-1]
    parts = path[len(prefix):].split("/")
    stem = PurePosixPath(parts[-1]).stem
    return ".".join([package, *parts[:-1], *(() if stem == "__init__" else (stem,))])


def _source_for(module: str, sources: dict[str, str], package_dir: str) -> str | None:
    prefix = package_dir.rstrip("/")
    relative = "/".join(module.split(".")[1:])
    path = f"{prefix}/{relative}.py"
    if path in sources:
        return path
    path = f"{prefix}/{relative}/__init__.py"
    return path if path in sources else None


_MISSING = object()


def _tree(path: str, sources: dict[str, str], trees: dict[str, ast.Module | None] | None = None) -> ast.Module | None:
    if trees is not None:
        return trees.get(path)
    try:
        return ast.parse(sources[path])
    except (KeyError, SyntaxError):
        return None


def _functions(tree: ast.Module | None) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    if tree is None:
        return {}
    return {node.name: node for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _imports(path: str, tree: ast.Module | None, sources: dict[str, str], package_dir: str) -> dict[str, _Module | _Function]:
    if tree is None:
        return {}
    current = (_module_name(path, package_dir) or "").split(".")
    package = current[:-1]
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = _source_for(alias.name, sources, package_dir)
                if target:
                    found[alias.asname or alias.name.split(".")[0]] = _Module(target)
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            if node.module:
                base += node.module.split(".")
            parent = ".".join(base)
            for alias in node.names:
                child = f"{parent}.{alias.name}" if parent else alias.name
                target = _source_for(child, sources, package_dir)
                if target:
                    found[alias.asname or alias.name] = _Module(target)
                    continue
                target = _source_for(parent, sources, package_dir)
                if target:
                    found[alias.asname or alias.name] = _Function(target, alias.name)
    return found


def _function(path: str, name: str, sources: dict[str, str], trees=None) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    return _functions(_tree(path, sources, trees)).get(name)


class _Routes:
    def __init__(self, sources: dict[str, str], package_dir: str, trees: dict[str, ast.Module | None]):
        self.sources = sources
        self.package_dir = package_dir.rstrip("/")
        self.trees = trees
        self.routes: dict[tuple[str, ...], _Function] = {}
        self.visited: set[tuple[str, str, tuple]] = set()

    def find(self) -> dict[tuple[str, ...], _Function]:
        path = f"{self.package_dir}/entry/cli/main.py"
        function = _function(path, "build_parser", self.sources, self.trees)
        if function:
            self._run(path, function, {"parser": _Parser(())})
        return self.routes

    def _run(self, module: str, function: ast.FunctionDef | ast.AsyncFunctionDef, values: dict,
             closure: dict | None = None):
        context = tuple(value.path for value in (*values.values(), *(closure or {}).values()) if isinstance(value, _Parser))
        arguments = tuple(value for value in values.get("__args__", ()) if isinstance(value, (str, int, float, bool, type(None))))
        key = (module, function.name, context, arguments)
        if key in self.visited:
            return None
        self.visited.add(key)
        values = {**_imports(module, _tree(module, self.sources, self.trees), self.sources, self.package_dir), **(closure or {}), **values}
        values.update({name: _Function(module, name) for name in _functions(_tree(module, self.sources, self.trees))})
        for arg, value in zip(function.args.args, values.pop("__args__", ())):
            values[arg.arg] = value
        for node in function.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                values[node.name] = _Function(module, node.name, dict(values), node)
            else:
                result = self._statement(module, node, values)
                if result is not _MISSING and result is not None:
                    return result
        return None

    def _statement(self, module: str, node: ast.stmt, values: dict):
        if isinstance(node, ast.Assign):
            value = self._eval(module, node.value, values)
            for target in node.targets:
                if isinstance(target, ast.Name):
                    values[target.id] = value
            return _MISSING
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            values[node.target.id] = self._eval(module, node.value, values) if node.value else None
            return _MISSING
        if isinstance(node, ast.Return):
            return self._eval(module, node.value, values)
        if isinstance(node, ast.Expr):
            self._eval(module, node.value, values)
            return _MISSING
        return _MISSING

    def _eval(self, module: str, node: ast.AST | None, values: dict):
        if node is None:
            return None
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return values.get(node.id)
        if isinstance(node, ast.Call):
            return self._call(module, node, values)
        if isinstance(node, ast.Attribute):
            base = self._eval(module, node.value, values)
            return _Function(base.path, node.attr) if isinstance(base, _Module) else None
        return None

    def _route(self, path, handler):
        if isinstance(path, _Parser) and isinstance(handler, _Function):
            self.routes[path.path] = handler

    def _call(self, module: str, node: ast.Call, values: dict):
        func = node.func
        if isinstance(func, ast.Attribute):
            base = self._eval(module, func.value, values)
            args = [self._eval(module, arg, values) for arg in node.args]
            if func.attr == "add_subparsers":
                return base
            if func.attr == "add_parser":
                name = args[0] if args else None
                return _Parser(base.path + (name,)) if isinstance(base, _Parser) and isinstance(name, str) else None
            if func.attr == "set_defaults":
                handler = next((self._eval(module, kw.value, values) for kw in node.keywords if kw.arg == "run"), None)
                self._route(base, handler)
                return base
            if isinstance(base, _Module):
                function = _function(base.path, func.attr, self.sources, self.trees)
                if function:
                    return self._run(base.path, function, {"__args__": tuple(args)})
            return base
        args = [self._eval(module, arg, values) for arg in node.args]
        if isinstance(func, ast.Name):
            name = func.id
            if name in ("_leaf", "_command") and len(args) > 3:
                path, command, handler = args[0], args[2], args[3]
                if isinstance(path, _Parser) and isinstance(command, str):
                    self._route(_Parser(path.path + (command,)), handler)
                    return _Parser(path.path + (command,))
            value = values.get(name)
            if isinstance(value, _Function):
                function = value.node or _function(value.module, value.name, self.sources, self.trees)
                if function:
                    return self._run(value.module, function, {"__args__": tuple(args)}, value.closure)
            if name in ("_Parser", "ArgumentParser"):
                return _Parser(())
        return None


def _is_entry(path: str, package_dir: str) -> bool:
    return path.startswith(package_dir.rstrip("/") + "/entry/")


class _PreparedUsage:
    def __init__(self, sources: dict[str, str], package_dir: str):
        self.sources = sources
        self.package_dir = package_dir.rstrip("/")
        self.trees = {}
        for path, text in sources.items():
            try:
                self.trees[path] = ast.parse(text)
            except SyntaxError:
                self.trees[path] = None
        self.routes = _Routes(sources, self.package_dir, self.trees).find()

    def reach(self, command: tuple[str, ...]) -> set[str]:
        matches = [(key, value) for key, value in self.routes.items() if command[:len(key)] == key]
        handler = max(matches, key=lambda item: len(item[0]), default=(None, None))[1]
        if handler is None:
            return set()
        result: set[str] = set()
        pending: list[tuple[str, str | None, bool]] = [(handler.module, handler.name, True)]
        seen_functions: set[tuple[str, str]] = set()

        def include(path: str, transitive: bool):
            if path not in self.sources or path in result:
                return
            result.add(path)
            if path.endswith("/ports.py"):
                prefix = path.rsplit("/", 1)[0] + "/adapters/"
                for adapter in self.sources:
                    if adapter.startswith(prefix) and adapter.endswith(".py"):
                        include(adapter, False)
            if transitive and not _is_entry(path, self.package_dir):
                tree = self.trees.get(path)
                for target in _imports(path, tree, self.sources, self.package_dir).values():
                    target_path = target.path if isinstance(target, _Module) else target.module if isinstance(target, _Function) else None
                    if target_path and not _is_entry(target_path, self.package_dir):
                        include(target_path, True)

        while pending:
            path, function_name, transitive = pending.pop()
            include(path, transitive)
            if function_name is None or (path, function_name) in seen_functions:
                continue
            seen_functions.add((path, function_name))
            function = _function(path, function_name, self.sources, self.trees)
            tree = self.trees.get(path)
            if function is None or tree is None:
                continue
            bindings = _imports(path, tree, self.sources, self.package_dir)
            for call in ast.walk(function):
                if not isinstance(call, ast.Call):
                    continue
                target = None
                target_name = None
                if isinstance(call.func, ast.Name):
                    value = bindings.get(call.func.id)
                    if isinstance(value, _Function):
                        target, target_name = value.module, value.name
                    elif isinstance(value, _Module):
                        target = value.path
                elif isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
                    value = bindings.get(call.func.value.id)
                    if isinstance(value, _Module):
                        target, target_name = value.path, call.func.attr
                    elif isinstance(value, _Function):
                        target, target_name = value.module, value.name
                if target is None:
                    continue
                include(target, not _is_entry(target, self.package_dir))
                if target_name is not None:
                    pending.append((target, target_name, not _is_entry(target, self.package_dir)))
        return result


def prepare(sources: dict[str, str], package_dir: str) -> _PreparedUsage:
    return _PreparedUsage(sources, package_dir)


def reach(command: tuple[str, ...], sources: dict[str, str], package_dir: str) -> set[str]:
    """Return files a CLI command can reach.

    # shortcut: static and approximate (no dynamic dispatch); upgrade if a missed e2e test stalls a task again.
    """
    return prepare(sources, package_dir).reach(command)
