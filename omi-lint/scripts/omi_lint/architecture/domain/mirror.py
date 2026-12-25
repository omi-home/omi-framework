"""Tests mirror their source module one to one (pure). `packages` is required."""
DOC_FOLDERS = ("skills", "templates", "core", "hooks")
_EXEMPT_NAMES = {"helpers.py", "conftest.py", "__init__.py"}
NO_TEST_SOURCES = {"__init__.py", "ports.py"}   # sources that need no mirrored test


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


def _pkg_folders(packages: dict[str, str], plugin: str | None, stack: str) -> list[str]:
    """Folders of every package under `plugin` (plugin) or src/ (python), sorted.

    Several packages can live under one plugin's `scripts/` (omi-squad: `harness`,
    `omi_squad`), so a test has one candidate source per package; the caller
    accepts the test when any candidate exists or is created by the plan.
    """
    if stack == "python":
        return sorted({f.strip("/")
                       for f in packages.values() if f.strip("/").startswith("src/")})
    prefix = f"{plugin}/scripts/" if plugin else "scripts/"
    return sorted({f.strip("/")
                   for f in packages.values() if f.strip("/").startswith(prefix)})


def expected_sources(test_rel: str, stack: str, packages: dict[str, str]) -> list[str]:
    """Candidate sources a test mirrors ([] when the test is exempt)."""
    parts = _parts(test_rel)
    if not parts or _is_exempt_test(parts):
        return []
    name = parts[-1]

    # JavaScript: <plugin>/tests/web/<feature>/<layer>/x.test.mjs
    #          <-> <plugin>/scripts/<pkg>/web/<feature>/<layer>/x.js (prefix kept, like Python)
    if name.endswith(".test.mjs") or name.endswith(".test.js"):
        stem = name[:-len(".test.mjs")] if name.endswith(".test.mjs") else name[:-len(".test.js")]
        if "tests" not in parts:
            return []
        i = parts.index("tests")
        plugin = "/".join(parts[:i])
        tail = parts[i + 1:]  # web/<feature>/<layer>/x.test.mjs
        if not tail or tail[0] != "web":
            return []
        return ["/".join([base, *tail[:-1], f"{stem}.js"])
                for base in _pkg_folders(packages, plugin or None, stack)]

    if not name.startswith("test_") or not name.endswith(".py"):
        return []
    stem = name[len("test_"):-3]

    if stack == "python":
        # tests/<feature>/<layer>/test_x.py <-> src/<pkg>/features/<feature>/<layer>/x.py
        # tests/shared/<layer>/test_x.py    <-> src/<pkg>/shared/<layer>/x.py (likewise entry/)
        if "tests" not in parts:
            return []
        i = parts.index("tests")
        tail = parts[i + 1:]
        out: list[str] = []
        for base in _pkg_folders(packages, None, "python"):
            if tail and tail[0] in ("shared", "entry"):
                out.append("/".join([base, *tail[:-1], f"{stem}.py"]) if len(tail) > 1 else f"{base}/{stem}.py")
            else:
                out.append("/".join([base, "features", *tail[:-1], f"{stem}.py"]))
        return out

    # plugin: <plugin>/tests/<feature>/<layer>/test_x.py ->
    #         <plugin>/scripts/<pkg>/<feature>/<layer>/x.py (shared/entry likewise)
    if "tests" not in parts:
        return []
    i = parts.index("tests")
    plugin = "/".join(parts[:i])
    tail = parts[i + 1:]
    out = ["/".join([base, *tail[:-1], f"{stem}.py"]) if len(tail) > 1 else f"{base}/{stem}.py"
           for base in _pkg_folders(packages, plugin or None, stack)]
    if len(tail) == 1:
        # A top-level test may also mirror an entry script run by path.
        out.append("/".join([plugin, "scripts", f"{stem}.py"]) if plugin else f"scripts/{stem}.py")
    return out


def expected_test(source_rel: str, stack: str, packages: dict[str, str]) -> str:
    """The test mirroring a source module (inverse of expected_sources)."""
    parts = _parts(source_rel)
    if not parts:
        return source_rel
    name = parts[-1]

    # JavaScript: <plugin>/scripts/<pkg>/web/<feature>/<layer>/x.js
    #          -> <plugin>/tests/web/<feature>/<layer>/x.test.mjs
    if name.endswith(".js") or name.endswith(".mjs"):
        if "web" not in parts:
            return f"{name.rsplit('.', 1)[0]}.test.mjs"
        i = parts.index("web")
        # <plugin>/scripts/<pkg>/web/... -> <plugin> is everything before scripts/
        plugin = "/".join(parts[:i - 2]) if i >= 2 and parts[i - 2] == "scripts" else ""
        tail = parts[i:]  # web/<feature>/<layer>/x.js
        stem = tail[-1].rsplit(".", 1)[0]
        head = f"{plugin}/tests" if plugin else "tests"
        return "/".join([head, *tail[:-1], f"{stem}.test.mjs"])

    stem = name[:-3] if name.endswith(".py") else name.rsplit(".", 1)[0]

    if stack == "python":
        # src/<pkg>/features/<feature>/<layer>/x.py -> tests/<feature>/<layer>/test_x.py
        # src/<pkg>/shared/<layer>/x.py / entry/..   -> tests/shared/... / tests/entry/...
        if "features" in parts:
            i = parts.index("features")
            tail = parts[i + 1:]
            return "/".join(["tests", *tail[:-1], f"test_{stem}.py"])
        if len(parts) >= 3 and parts[0] == "src":
            tail = parts[2:]  # shared/<layer>/x.py, entry/...
            return "/".join(["tests", *tail[:-1], f"test_{stem}.py"])
        return f"tests/test_{stem}.py"

    # plugin: <plugin>/scripts/<pkg>/<feature>/<layer>/x.py ->
    #         <plugin>/tests/<feature>/<layer>/test_x.py
    if "scripts" in parts:
        i = parts.index("scripts")
        plugin = "/".join(parts[:i])
        head = f"{plugin}/tests" if plugin else "tests"
        # Entry script run by path: <plugin>/scripts/x.py -> <plugin>/tests/test_x.py.
        if i + 2 == len(parts):
            return f"{head}/test_{stem}.py"
        tail = parts[i + 2:]  # after <pkg>
        return "/".join([head, *tail[:-1], f"test_{stem}.py"]) if len(tail) > 1 else f"{head}/test_{stem}.py"
    return f"tests/test_{stem}.py"
