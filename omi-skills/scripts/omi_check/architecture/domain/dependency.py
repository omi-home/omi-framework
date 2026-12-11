"""The dependency rule: what a layer may import (pure)."""
from .place import Place

IO_MODULES = frozenset({
    "subprocess", "sqlite3", "socket", "urllib", "http", "shutil", "tempfile",
    "threading", "asyncio", "multiprocessing", "os", "requests", "webbrowser",
})

JS_IO_MODULES = frozenset({"fs", "child_process", "http", "https", "net", "os"})

PY_RULES = {
    # layer -> layers it must not import (own feature; cross-feature use_cases/adapters
    # are caught by the cross-feature rule below)
    "domain": ("use_cases", "adapters", "entry", "ports"),
    "use_cases": ("adapters", "entry"),
    "adapters": ("entry",),
    "ports": (),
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
    return _top(module) in IO_MODULES


def _is_js_io(module: str) -> bool:
    # JS: any node:* builtin, or a bare I/O builtin module (fs.promises -> "fs").
    if module.startswith("node:"):
        return True
    return _top(module) in JS_IO_MODULES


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

    # Cross-feature: another feature's use_cases/adapters (and JS equivalents) forbidden.
    if dst.feature is not None and src.feature is not None and not _same_feature(src, dst):
        if dst.layer in ("use_cases", "adapters", "use-cases"):
            return f"{src.feature} imports {dst.feature}.{dst.layer}"

    # Layer rules (same feature, or either side shared/entry).
    rules = JS_RULES if src.layer in ("model", "use-cases", "api", "components") else PY_RULES
    banned = rules.get(src.layer, ())
    if dst.layer in banned:
        return f"{src.layer} imports {dst.layer}"

    # domain/use_cases reaching an entry or another layer's file via a path-like module
    # (JS adapters use resolved paths already as dst; covered above).
    return None
