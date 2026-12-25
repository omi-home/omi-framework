"""The dependency rule: what a layer may import (pure)."""
from dataclasses import dataclass

from .place import Place

IO_MODULES = frozenset({
    "subprocess", "sqlite3", "socket", "urllib", "http", "shutil", "tempfile",
    "threading", "asyncio", "multiprocessing", "os", "requests", "webbrowser",
})

# Whole modules that are I/O; `pathlib` is I/O only through its concrete classes.
PATH_IO_MODULES = frozenset({"glob", "io"})
PATH_IO_CLASSES = frozenset({"pathlib", "pathlib.Path", "pathlib.PosixPath", "pathlib.WindowsPath"})

# Not `replace` or `stat`: str.replace and datetime.replace are everywhere in pure code.
PATH_IO_METHODS = frozenset({
    "read_text", "write_text", "read_bytes", "write_bytes", "open", "mkdir", "makedirs", "unlink",
    "rmdir", "touch", "iterdir", "glob", "rglob", "exists", "is_file", "is_dir", "rename", "chmod",
    "symlink_to",
})

JS_IO_MODULES = frozenset({"fs", "child_process", "http", "https", "net", "os"})

PY_RULES = {
    # layer -> layers it must not import (own feature; cross-feature use_cases/adapters
    # are caught by the cross-feature rule below)
    "domain": ("use_cases", "adapters", "entry", "ports"),
    "use_cases": ("adapters", "entry"),
    "adapters": ("entry",),
    "ports": ("use_cases", "adapters", "entry"),
    "entry": (),
    None: (),
}

JS_RULES = {
    "model": ("use-cases", "api", "components"),
    "use-cases": ("components",),
    "api": ("components",),
    "components": ("api",),
    "entry": (),
    None: (),
}


def _top(module: str) -> str:
    return module.split(".", 1)[0]


def _is_io(module: str) -> bool:
    # import os.path / from os import path -> top-level "os"; urllib.request -> "urllib"
    return _top(module) in IO_MODULES or _top(module) in PATH_IO_MODULES or module in PATH_IO_CLASSES


def _is_js_io(module: str) -> bool:
    # JS: any node:* builtin, or a bare I/O builtin module (fs/promises -> "fs").
    if module.startswith("node:"):
        return True
    return module.split("/", 1)[0] in JS_IO_MODULES


def _same_feature(src: Place, dst: Place) -> bool:
    if src.feature is None or dst.feature is None:
        return src.feature is dst.feature
    return src.feature == dst.feature and src.package == dst.package


def problem(src: Place, module: str, dst: Place | None = None) -> str | None:
    """None when the import is allowed, else the problem text."""
    if src.layer == "entry":
        return None

    # I/O in domain / use_cases (Python) and model / use-cases (JS domain equivalents)
    if src.layer in ("domain", "use_cases") and dst is None and _is_io(module):
        return f"{src.layer} imports {module} (I/O)"
    if src.layer in ("model", "use-cases") and dst is None and _is_js_io(module):
        return f"{src.layer} imports {module} (I/O)"

    if dst is None:
        return None

    # Another top-level package follows the cross-feature layer rule whatever the app scope:
    # domain/use_cases may use its domain/ports only; adapters may use any layer.
    if dst.package != src.package:
        if src.layer in ("domain", "use_cases") and dst.layer in ("use_cases", "adapters", "entry", "use-cases", "api"):
            return f"{src.layer} imports {dst.package} (another package; go through a port)"
        if src.layer == "adapters":
            return None

    # Cross-feature: another feature's use_cases/adapters/api (and JS equivalents) forbidden.
    if dst.feature is not None and src.feature is not None and not _same_feature(src, dst):
        if dst.layer in ("use_cases", "adapters", "use-cases", "api"):
            return f"{src.feature} imports {dst.feature}.{dst.layer}"

    # Layer rules (same feature, or either side shared/entry).
    rules = JS_RULES if src.layer in ("model", "use-cases", "api", "components") else PY_RULES
    banned = rules.get(src.layer, ())
    if dst.layer in banned:
        return f"{src.layer} imports {dst.layer}"

    return None


@dataclass(frozen=True)
class IoCall:
    """A file I/O looking call: `name` is `open` for the builtin, else the method name."""
    line: int
    name: str
    receiver_is_port: bool


def private_import_problem(src: Place, src_module: str, imported: str,
                           dst: Place | None) -> str | None:
    """None when the import is allowed, else the problem text (a use_cases file must not
    import a private name from another use_cases module)."""
    if src.layer != "use_cases" or dst is None or dst.layer != "use_cases":
        return None
    name = imported.rsplit(".", 1)[-1]
    if not name.startswith("_") or name.startswith("__"):
        return None
    module = imported.rsplit(".", 1)[0] if "." in imported else ""
    if module == src_module:
        return None
    return f"use_cases imports private {name} from {module}"


def io_call_problem(src: Place, call: IoCall) -> str | None:
    """None when the call is allowed, else the problem text (domain/use_cases do no path I/O)."""
    if src.layer not in ("domain", "use_cases"):
        return None
    if call.name in PATH_IO_METHODS and not call.receiver_is_port:
        return f"{src.layer} does file I/O ({call.name})"
    return None
