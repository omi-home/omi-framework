"""Find tests that use a module a plan task modifies but that are neither in the task's Files nor marked Unaffected.
Static scan with `re` only: no test is run."""
import re
from pathlib import Path

_SUFFIXES = (".py", ".mjs", ".js")
_SKIP = {"node_modules", ".git", "__pycache__"}


def _target(module_path: str):
    """(package, module, is_entry_script) of a modified file, from its nearest `scripts/` parent folder."""
    parts = module_path.split("/")
    if "scripts" not in parts[:-1]:
        return None, Path(parts[-1]).stem, False
    idx = max(i for i, p in enumerate(parts[:-1]) if p == "scripts")
    between = parts[idx + 1:-1]
    stem = Path(parts[-1]).stem
    return (".".join(between) or None), stem, (not between and parts[-1].endswith(".py"))


def _python_uses(text: str, package: str, module: str) -> bool:
    pkg, mod = re.escape(package), re.escape(module)
    if re.search(rf"^[ \t]*import[ \t]+[^\n#]*?\b{pkg}\.{mod}(?!\w)", text, re.M):
        return True
    if re.search(rf"^[ \t]*from[ \t]+{pkg}\.{mod}[ \t]+import\b", text, re.M):
        return True
    for m in re.finditer(rf"^[ \t]*from[ \t]+{pkg}[ \t]+import[ \t]*(\([^)]*\)|[^\n]*)", text, re.M):
        names = re.sub(r"#[^\n]*", "", m.group(1)).strip("() \t\n")
        if any(part.split()[:1] == [module] for part in names.split(",")):
            return True
    return False


def uses(test_path: str, text: str, module_path: str) -> bool:
    package, module, entry = _target(module_path)
    if entry:
        plugin = module_path.split("/")[0]
        return (test_path.split("/")[0] == plugin
                and re.search(rf"(?<![\w.-]){re.escape(Path(module_path).name)}(?!\w)", text) is not None)
    if module_path.endswith((".js", ".mjs")):
        if not test_path.endswith((".js", ".mjs")):
            return False
        return re.search(rf"""\bimport\b[^;]*?\bfrom\s*["'][^"']*/{re.escape(module)}\.m?js["']""", text) is not None
    return bool(package) and test_path.endswith(".py") and _python_uses(text, package, module)


def _tests(repo_dir: Path) -> list[str]:
    found = []
    for folder in sorted(repo_dir.rglob("tests")):
        if not folder.is_dir() or _SKIP & set(folder.relative_to(repo_dir).parts):
            continue
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix in _SUFFIXES and not _SKIP & set(path.parts):
                found.append(path.relative_to(repo_dir).as_posix())
    return sorted(set(found))


def check(plan: dict, repo_dir: Path) -> list[dict]:
    repo_dir = Path(repo_dir)
    if not repo_dir.is_dir():
        return []
    tests, cache, out = _tests(repo_dir), {}, []

    def text_of(rel):
        if rel not in cache:
            try:
                cache[rel] = (repo_dir / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                cache[rel] = ""
        return cache[rel]

    for task in plan["tasks"]:
        covered = {p for _, p in task["files"]} | set(task.get("unaffected", []))
        for module in dict.fromkeys(p for action, p in task["files"] if action == "modify"):
            for test in tests:
                if test not in covered and uses(test, text_of(test), module):
                    out.append({"task": task["number"], "test": test, "module": module})
    return sorted(out, key=lambda f: (f["task"], f["test"], f["module"]))


def line(finding: dict) -> str:
    return (f"Task {finding['task']}: {finding['test']} uses {finding['module']}:"
            " add it to Files or mark it Unaffected")
