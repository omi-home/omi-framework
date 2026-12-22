"""The dependency rule for React and Next.js: what a layer may import (pure)."""
from .library_rules import NODE_IO_MODULES, WEB_HTTP_CLIENTS, WEB_UI_LIBRARIES, library_of
from .web_layout import WebPlace

_REFUSED_LAYERS = {
    "model": ("use-cases", "api", "components"),
    "use-cases": ("components",),
    "api": ("components",),
    "components": ("api",),
}


def _name(p: WebPlace) -> str:
    if p.area == "entry":
        return "entry"
    if p.area == "ui":
        return "components/ui"
    return f"{p.feature or 'shared'}/{p.layer or 'root'}"


def _dst_layer(dst: WebPlace) -> str | None:
    return "components" if dst.area == "ui" else dst.layer


def web_problem(src: WebPlace, specifier: str, dst: WebPlace | None) -> str | None:
    """None when the import is allowed, else the problem text."""
    if src.area == "ui":
        return None
    if dst is None:
        lib = library_of(specifier)
        if src.layer == "model" and lib in WEB_UI_LIBRARIES:
            return f"{_name(src)} imports {lib} (UI library)"
        if src.layer in ("model", "use-cases", "components"):
            if lib in NODE_IO_MODULES:
                return f"{_name(src)} imports {lib} (Node I/O)"
            if lib in WEB_HTTP_CLIENTS:
                return f"{_name(src)} imports {lib} (HTTP client)"
        return None
    if src.area == "shared" and dst.area == "feature":
        return f"{_name(src)} imports {_name(dst)} (a feature)"
    layer = _dst_layer(dst)
    refused = ("api",) if src.area == "entry" else _REFUSED_LAYERS.get(src.layer or "", ())
    if layer in refused:
        return f"{_name(src)} imports {_name(dst)}"
    if src.area == "feature" and dst.area == "feature" and dst.feature != src.feature:
        if layer in ("use-cases", "api"):
            return f"{_name(src)} imports {_name(dst)} (another feature)"
    return None


def fetch_problem(src: WebPlace) -> str | None:
    """A call of the global fetch( is refused everywhere but in layer api and shadcn's components/ui/."""
    if src.layer == "api" or src.area == "ui":
        return None
    return f"{_name(src)} calls fetch("


def web_fix(src: WebPlace, dst: WebPlace | None) -> str:
    """Where the code goes instead."""
    if dst is None:
        if src.layer == "model":
            return "keep model pure: move the call into api/ and the hook into use-cases/"
        return "move the call into api/ and reach it through use-cases/"
    if src.area == "shared" and dst.area == "feature":
        return "move the shared code out of the feature into shared/, or pass the value in"
    if src.area == "feature" and dst.area == "feature" and dst.feature != src.feature and dst.layer in ("use-cases", "api"):
        return "import the other feature's model or components, or move the shared code into shared/"
    if src.area == "entry":
        return "call a use-cases/ function instead; use-cases calls api/"
    if src.layer == "components":
        return "call a use-cases/ function (or hook) instead; use-cases calls api/"
    if src.layer == "api":
        return "api returns data only: move the UI into components/"
    return "move the code that needs it into a layer that may use it, or pass it in as an argument"
