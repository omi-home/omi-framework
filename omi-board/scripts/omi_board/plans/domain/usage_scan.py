"""Does a test file use a module: a static scan of its imports with `re` only; no test is run."""
import re
from pathlib import PurePosixPath

SUFFIXES = (".py", ".mjs", ".js")


def module_target(module_path: str):
    """(package, module, is_entry_script) of a modified file, from its nearest `scripts/` parent folder."""
    parts = module_path.split("/")
    if "scripts" not in parts[:-1]:
        folders = parts[1:-1] if parts[0] == "src" and len(parts) > 1 else parts[:-1]   # src layout: package starts after src/
        return (".".join(folders) or None), PurePosixPath(parts[-1]).stem, False
    idx = max(i for i, p in enumerate(parts[:-1]) if p == "scripts")
    between = parts[idx + 1:-1]
    stem = PurePosixPath(parts[-1]).stem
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


def _noncode_uses(text: str, module_path: str) -> bool:
    parts = module_path.split("/")
    folder, name = (parts[-2], parts[-1]) if len(parts) > 1 else ("", parts[-1])
    # A value joined to the quoted file: d / "SKILL.md", Path(d) / "SKILL.md", parents[2] / "SKILL.md".
    # A closing quote before the `/` is not in the class: a quoted folder decides by its name below.
    if re.search(rf"""[\w.)\]]+\s*/\s*(["']){re.escape(name)}\1""", text):
        return True
    if not folder:
        return False
    # Quoted path parts joined with `/` read as one path: "plan" / "SKILL.md" is plan/SKILL.md.
    collapsed = re.sub(r"""["']\s*/\s*["']""", "/", text)
    esc = re.escape
    # <parent>/<file> as whole path segments: "plan/SKILL.md", plan/SKILL.md (not myplan/SKILL.md).
    return re.search(rf"(?<![\w.-]){esc(folder)}/{esc(name)}(?![\w.-])", collapsed) is not None


def uses(test_path: str, text: str, module_path: str) -> bool:
    if not module_path.endswith(SUFFIXES):
        plugin = module_path.split("/")[0]
        same = test_path.split("/")[0] == plugin or test_path.startswith("tests/")
        if not same:
            return False
        return _noncode_uses(text, module_path)
    package, module, entry = module_target(module_path)
    if entry:
        plugin = module_path.split("/")[0]   # a repo-root scripts/ folder has no plugin: any test may use it
        return ((plugin == "scripts" or test_path.split("/")[0] == plugin)
                and re.search(rf"(?<![\w.-]){re.escape(PurePosixPath(module_path).name)}(?!\w)", text) is not None)
    if module_path.endswith((".js", ".mjs")):
        if not test_path.endswith((".js", ".mjs")):
            return False
        return re.search(rf"""\bimport\b[^;]*?\bfrom\s*["'][^"']*/{re.escape(module)}\.m?js["']""", text) is not None
    return bool(package) and test_path.endswith(".py") and _python_uses(text, package, module)
