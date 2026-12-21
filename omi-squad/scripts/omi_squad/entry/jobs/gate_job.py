"""Gate slot work: scope check, verify commands, rebase on develop (lockfiles regenerated), fast-forward develop.

python3 gate_job.py scope  --repo DIR --branch task/KEY --files PATH... [--base develop]
python3 gate_job.py tests  --repo DIR --branch task/KEY [--base develop]
python3 gate_job.py verify --cwd DIR --log FILE -- COMMAND
python3 gate_job.py rebase --repo DIR --branch task/KEY [--base develop]
python3 gate_job.py ff     --repo DIR --branch task/KEY [--base develop]
"""
import argparse
import ast
import fnmatch
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

from jobkit import JobError, git, lines, ok, run

LOCKFILES = {"go.sum": "go mod tidy", "package-lock.json": "npm install --package-lock-only",
             "pnpm-lock.yaml": "pnpm install --lockfile-only", "uv.lock": "uv lock"}
NO_EDITOR = {**os.environ, "GIT_EDITOR": "true"}


def _checkout(repo, branch: str) -> None:
    git(repo, "fetch", "-q", "--prune", "origin")
    if not ok(repo, "rev-parse", "--verify", "-q", f"origin/{branch}"):
        raise JobError(f"{branch} is not on the hub")
    git(repo, "checkout", "-q", "-f", "-B", branch, f"origin/{branch}")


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


def _main_guard(node) -> bool:
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__"
            and isinstance(node.test.ops[0], ast.Eq))


def hidden_tests(text: str) -> list[tuple[str, int]]:
    """(name, line) of every `test*` def pytest cannot collect: nested in a function, in a nested class, or
    under `if __name__ == ...:`. Other module-level `if`/`for`/`while`/`with`/`try` blocks run on import, so
    they count as the module body. Unparsable text yields []."""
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
            elif _main_guard(node):
                scan(node.orelse, in_class)       # the else branch runs on import
                hide(node.body)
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


def _patch_id(repo, base: str, branch: str) -> str | None:
    """First field of `git patch-id --stable` of the base...branch diff, None when the diff is empty."""
    diff = git(repo, "diff", f"origin/{base}...origin/{branch}", check=False)
    if not diff:
        return None
    result = subprocess.run(["git", "-C", str(repo), "patch-id", "--stable"], input=diff, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    fields = result.stdout.split()
    return fields[0] if fields else None


def scope(args) -> dict:
    git(args.repo, "fetch", "-q", "--prune", "origin")
    changed = lines(git(args.repo, "diff", "--name-only", f"origin/{args.base}...origin/{args.branch}"))
    allowed = args.files or []
    outside = [path for path in changed
               if not any(path == a or (a.endswith("/") and path.startswith(a)) for a in allowed)]
    return {"ok": not outside, "outside": outside,
            "patch_id": _patch_id(args.repo, args.base, args.branch)}


def _show(repo, ref: str, path: str) -> str:
    return git(repo, "show", f"{ref}:{path}", check=False) or ""


def _changed_paths(repo, base: str, branch: str) -> list[str]:
    return lines(git(repo, "diff", "--name-only", "--no-renames", f"origin/{base}...origin/{branch}"))


def _browser_files(repo, branch: str) -> list[str]:
    """The `*.browser.mjs` files tracked on the branch (repo-relative, in tree order): the gate runs each as a
    browser step for a web task (OMI-361). `git ls-files` reads the gate clone's working tree, which may sit on
    another branch, so list the branch's own tree and keep the suffix."""
    return [path for path in lines(git(repo, "ls-tree", "-r", "--name-only", f"origin/{branch}"))
            if path.endswith(".browser.mjs")]


def _fork_point(repo, base: str, branch: str) -> str:
    return git(repo, "merge-base", f"origin/{base}", f"origin/{branch}")


def _added_test_files(repo, base: str, branch: str) -> list[str]:
    """Test files the branch adds (or renames into place): its diff's added names, in diff order.
    Only names matching `_TEST_FILE_GLOBS` count, so helpers and fixtures under `tests/` are skipped."""
    rows = lines(git(repo, "diff", "--name-status", f"origin/{base}...origin/{branch}"))
    added = []
    for row in rows:
        parts = row.split("\t")
        status = parts[0][:1]
        if status == "A":
            path = parts[1]
        elif status == "R" and len(parts) == 3:
            path = parts[2]
        else:
            continue
        if _matches_test_glob(path) and path not in added:
            added.append(path)
    return added


def tests(args) -> dict:
    git(args.repo, "fetch", "-q", "--prune", "origin")
    diff = git(args.repo, "diff", "--no-renames", "-U0", f"origin/{args.base}...origin/{args.branch}")
    files = count_tests(diff)
    duplicates: list[dict] = []
    hidden: list[dict] = []
    fork = _fork_point(args.repo, args.base, args.branch)
    for path in _changed_paths(args.repo, args.base, args.branch):
        if not (_is_test_file(path) and path.endswith(".py")):
            continue
        branch_pairs = duplicate_tests(_show(args.repo, f"origin/{args.branch}", path))
        base_pairs = duplicate_tests(_show(args.repo, fork, path))
        # Only when the branch has more pairs; report tests not already in a duplicate group on the base.
        # Prefer the pair member absent from every base test name (a copy inserted above a base test would
        # otherwise be reported as the base test); fall back to the current choice.
        in_base = {name for pair in base_pairs for name in pair}
        on_base = _test_names(_show(args.repo, fork, path))
        reported: set[str] = set()
        for later, earlier in branch_pairs if len(branch_pairs) > len(base_pairs) else []:
            fresh = [(t, o) for t, o in ((later, earlier), (earlier, later)) if t not in in_base]
            if not fresh:
                continue
            novel = [(t, o) for t, o in fresh if t not in on_base]
            chosen = novel[0] if novel else fresh[0]
            if chosen[0] not in reported:
                reported.add(chosen[0])
                duplicates.append({"path": path, "test": chosen[0], "copy_of": chosen[1]})
        on_fork = {name for name, _ in hidden_tests(_show(args.repo, fork, path))}
        hidden += [{"path": path, "test": name, "line": line}
                   for name, line in hidden_tests(_show(args.repo, f"origin/{args.branch}", path))
                   if name not in on_fork]
    duplicates.sort(key=lambda d: (d["path"], d["test"]))
    hidden.sort(key=lambda h: (h["path"], h["line"]))
    return {"ok": True, "removed": sum(f["removed"] for f in files),
            "added": sum(f["added"] for f in files), "files": files,
            "asserts_removed": sum(f["asserts_removed"] for f in files),
            "asserts_added": sum(f["asserts_added"] for f in files),
            "duplicates": duplicates,
            "hidden_tests": hidden, "added_test_files": _added_test_files(args.repo, args.base, args.branch),
            "browser_files": _browser_files(args.repo, args.branch)}


def verify(args) -> dict:
    command = " ".join(args.cmd)
    result = subprocess.run(command, shell=True, cwd=args.cwd, capture_output=True, text=True, encoding="utf-8",
                            errors="replace")
    output = result.stdout + result.stderr
    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(f"$ {command}\n{output}\nexit {result.returncode}\n", encoding="utf-8")
    return {"ok": result.returncode == 0, "exit": result.returncode, "tail": "\n".join(output.splitlines()[-40:])}


def _regenerate(repo, paths: list[str]) -> None:
    for path in paths:
        name = PurePosixPath(path).name
        command = os.environ.get(f"OMI_LOCKFILE_CMD_{name}", LOCKFILES[name])
        git(repo, "checkout", "--ours", "--", path)   # during a rebase "ours" is the develop side
        folder = Path(repo) / PurePosixPath(path).parent
        result = subprocess.run(command, shell=True, cwd=folder, capture_output=True, text=True)
        if result.returncode != 0:
            raise JobError(f"'{command}' failed in {PurePosixPath(path).parent}: {result.stderr.strip()[-200:]}")
        git(repo, "add", "--", path)


def _abort(repo, branch: str) -> None:
    git(repo, "rebase", "--abort", check=False)
    git(repo, "checkout", "-q", "-f", "-B", branch, f"origin/{branch}")


def rebase(args) -> dict:
    repo = args.repo
    _checkout(repo, args.branch)
    if ok(repo, "merge-base", "--is-ancestor", f"origin/{args.base}", "HEAD"):
        return {"ok": True, "noop": True, "head_sha": git(repo, "rev-parse", "HEAD"), "conflicts": []}
    if not ok(repo, "rebase", "-q", f"origin/{args.base}"):
        while True:
            conflicts = lines(git(repo, "diff", "--name-only", "--diff-filter=U"))
            if not conflicts or any(PurePosixPath(p).name not in LOCKFILES for p in conflicts):
                _abort(repo, args.branch)
                return {"ok": False, "noop": False, "head_sha": git(repo, "rev-parse", "HEAD"),
                        "conflicts": conflicts}
            try:
                _regenerate(repo, conflicts)
            except JobError:
                _abort(repo, args.branch)   # never leave the gate clone mid-rebase for the next task
                raise
            if subprocess.run(["git", "-C", str(repo), "rebase", "--continue"], capture_output=True,
                              env=NO_EDITOR).returncode == 0:
                break
    git(repo, "push", "-q", "--force-with-lease", "origin", f"HEAD:refs/heads/{args.branch}")
    return {"ok": True, "noop": False, "head_sha": git(repo, "rev-parse", "HEAD"), "conflicts": []}


def ff(args) -> dict:
    repo = args.repo
    _checkout(repo, args.branch)
    if not ok(repo, "push", "-q", "origin", f"HEAD:refs/heads/{args.base}"):
        return {"ok": False, "error": "develop moved"}
    git(repo, "push", "-q", "origin", "--delete", args.branch, check=False)
    git(repo, "fetch", "-q", "--prune", "origin")
    return {"ok": True, "develop_sha": git(repo, "rev-parse", f"origin/{args.base}")}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gate_job.py")
    p.add_argument("command", choices=("scope", "tests", "verify", "rebase", "ff"))
    p.add_argument("--repo")
    p.add_argument("--branch")
    p.add_argument("--base", default="develop")
    p.add_argument("--files", nargs="*")
    p.add_argument("--cwd")
    p.add_argument("--log")
    return p


if __name__ == "__main__":
    sys.exit(run({"scope": scope, "tests": tests, "verify": verify, "rebase": rebase, "ff": ff}, parser()))
