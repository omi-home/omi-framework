"""Tests mirror their source module one to one (pure)."""
from .place import JS_LAYERS, PY_LAYERS

DOC_FOLDERS = ("skills", "templates", "core", "hooks")
_EXEMPT_NAMES = {"helpers.py", "conftest.py", "__init__.py"}


def _parts(rel: str) -> list[str]:
    return [p for p in rel.removeprefix("./").split("/") if p]


def _is_exempt_test(parts: list[str]) -> bool:
    name = parts[-1] if parts else ""
    if name in _EXEMPT_NAMES or name.startswith("fake_"):
        return True
    if any(p in ("fixtures", "e2e") for p in parts[:-1]):
        return True
    # test_<folder>.py whose <folder> is a document folder at the plugin root.
    if name.startswith("test_") and name.endswith(".py"):
        folder = name[len("test_"):-3]
        if folder in DOC_FOLDERS:
            return True
    return False


def _plugin_pkg(packages: dict[str, str] | None, stack: str) -> tuple[str, str] | None:
    """(package name, its folder) of the plugin's single package, if known."""
    if not packages:
        return None
    for name, folder in packages.items():
        return name, folder.strip("/")
    return None


def expected_source(test_rel: str, stack: str, packages: dict[str, str] | None = None) -> str | None:
    """The source a test mirrors, or None when the test is exempt."""
    parts = _parts(test_rel)
    if not parts or _is_exempt_test(parts):
        return None
    name = parts[-1]

    # JavaScript: tests/web/<feature>/<layer>/x.test.mjs <-> web/<feature>/<layer>/x.js
    if name.endswith(".test.mjs") or name.endswith(".test.js"):
        stem = name[:-len(".test.mjs")] if name.endswith(".test.mjs") else name[:-len(".test.js")]
        ext = ".js"  # sources are web/.../x.js; tests are x.test.mjs (plan Global Constraints)
        # tests/web/items/model/item.test.mjs -> web/items/model/item.js
        if "tests" in parts:
            i = parts.index("tests")
            tail = parts[i + 1:]
            if tail and tail[0] == "web":
                return "/".join(["web", *tail[1:-1], f"{stem}{ext}"]) if len(tail) > 1 else f"web/{stem}{ext}"
        return None

    if not name.startswith("test_") or not name.endswith(".py"):
        return None
    stem = name[len("test_"):-3]

    if stack == "python":
        # tests/<feature>/<layer>/test_x.py -> src/<pkg>/features/<feature>/<layer>/x.py
        # the package name is unknown from the path alone; Task 4 supplies it via the tree.
        pkg = _plugin_pkg(packages, stack)
        pkg_name = pkg[0] if pkg else "app"
        if "tests" in parts:
            i = parts.index("tests")
            tail = parts[i + 1:]
            return "/".join([f"src/{pkg_name}/features", *tail[:-1], f"{stem}.py"])
        return None

    # plugin: <plugin>/tests/<feature>/<layer>/test_x.py ->
    #         <plugin>/scripts/<pkg>/<feature>/<layer>/x.py
    pkg = _plugin_pkg(packages, stack)
    if "tests" not in parts:
        return None
    i = parts.index("tests")
    plugin = "/".join(parts[:i])
    tail = parts[i + 1:]  # feature/layer/.../test_x.py (shared/entry likewise)
    if pkg:
        pkg_name, folder = pkg
        # folder is e.g. omi-squad/scripts/omi_squad; rebuild from it when it shares the plugin.
        if folder.startswith(f"{plugin}/scripts/") if plugin else "scripts/" in folder:
            base = folder
        else:
            base = f"{plugin}/scripts/{pkg_name}" if plugin else f"scripts/{pkg_name}"
    else:
        # No map: the common single-package plugin layout.
        base = f"{plugin}/scripts/<pkg>" if plugin else "scripts/<pkg>"
        # When the plugin is omi-squad the package is omi_squad (the usual case in tests).
        if plugin.endswith("omi-squad"):
            base = f"{plugin}/scripts/omi_squad"
        elif plugin.endswith("omi-board"):
            base = f"{plugin}/scripts/omi_board"
        elif plugin.endswith("omi-skills"):
            base = f"{plugin}/scripts/omi_check"
    return "/".join([base, *tail[:-1], f"{stem}.py"]) if len(tail) > 1 else f"{base}/{stem}.py"


def expected_test(source_rel: str, stack: str, packages: dict[str, str] | None = None) -> str:
    """The test mirroring a source module (inverse of expected_source)."""
    parts = _parts(source_rel)
    if not parts:
        return source_rel
    name = parts[-1]

    # JavaScript: web/<feature>/<layer>/x.js -> tests/web/<feature>/<layer>/x.test.mjs
    if name.endswith(".js") or name.endswith(".mjs"):
        if "web" in parts:
            i = parts.index("web")
            tail = parts[i + 1:]
            stem = tail[-1].rsplit(".", 1)[0] if tail else name.rsplit(".", 1)[0]
            mid = tail[:-1]
            return "/".join(["tests", "web", *mid, f"{stem}.test.mjs"])
        return f"{name.rsplit('.', 1)[0]}.test.mjs"

    stem = name[:-3] if name.endswith(".py") else name.rsplit(".", 1)[0]

    if stack == "python":
        # src/<pkg>/features/<feature>/<layer>/x.py -> tests/<feature>/<layer>/test_x.py
        if "features" in parts:
            i = parts.index("features")
            tail = parts[i + 1:]  # feature/layer/x.py (shared/ likewise: features skipped)
            return "/".join(["tests", *tail[:-1], f"test_{stem}.py"])
        return f"tests/test_{stem}.py"

    # plugin: <plugin>/scripts/<pkg>/<feature>/<layer>/x.py ->
    #         <plugin>/tests/<feature>/<layer>/test_x.py
    if "scripts" in parts:
        i = parts.index("scripts")
        plugin = "/".join(parts[:i])
        tail = parts[i + 2:]  # after <pkg>
        head = f"{plugin}/tests" if plugin else "tests"
        return "/".join([head, *tail[:-1], f"test_{stem}.py"]) if len(tail) > 1 else f"{head}/test_{stem}.py"
    return f"tests/test_{stem}.py"
