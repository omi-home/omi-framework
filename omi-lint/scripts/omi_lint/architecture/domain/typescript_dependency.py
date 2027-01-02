"""The dependency rule for a TypeScript API: what a layer may import (pure)."""
from .library_rules import NODE_IO_MODULES, TS_DATABASE_DRIVERS, TS_FRAMEWORKS, WEB_HTTP_CLIENTS, library_of
from .web_layout import WebPlace

_REFUSED_LAYERS = {
    "domain": ("use-cases", "adapters", "ports", "entry"),
    "ports": ("use-cases", "adapters", "entry"),
    "use-cases": ("adapters", "entry"),
    "adapters": ("entry",),
}
_PRIVATE_LAYERS = ("use-cases", "adapters")   # never imported by another feature
_NO_IO_LAYERS = ("domain", "ports", "use-cases")
_IO_LIBRARIES = (
    (NODE_IO_MODULES, "Node I/O"),
    (WEB_HTTP_CLIENTS, "HTTP client"),
    (TS_FRAMEWORKS, "web framework"),
    (TS_DATABASE_DRIVERS, "database driver"),
)


def _name(p: WebPlace) -> str:
    return "entry" if p.area == "entry" else f"{p.feature or 'shared'}/{p.layer or 'root'}"


def _other_feature(src: WebPlace, dst: WebPlace) -> bool:
    """True when dst is a private layer of another feature."""
    return (src.area == "feature" and dst.area == "feature" and dst.feature != src.feature
            and dst.layer in _PRIVATE_LAYERS)


def typescript_problem(src: WebPlace, specifier: str, dst: WebPlace | None) -> str | None:
    """None when the import is allowed, else the problem text."""
    if dst is None:
        if src.layer in _NO_IO_LAYERS:
            lib = library_of(specifier)
            for names, kind in _IO_LIBRARIES:
                if lib in names:
                    return f"{_name(src)} imports {lib} ({kind})"
        return None
    if src.area == "shared" and dst.area == "feature":
        return f"{_name(src)} imports {_name(dst)} (a feature)"
    if (dst.layer or dst.area) in _REFUSED_LAYERS.get(src.layer or "", ()):
        return f"{_name(src)} imports {_name(dst)}"
    if _other_feature(src, dst):
        return f"{_name(src)} imports {_name(dst)} (another feature)"
    return None


def typescript_fetch_problem(src: WebPlace) -> str | None:
    """A call of the global fetch( is refused in the layers without I/O."""
    return f"{_name(src)} calls fetch(" if src.layer in _NO_IO_LAYERS else None


def typescript_fix(src: WebPlace, dst: WebPlace | None) -> str:
    """Where the code goes instead."""
    if dst is not None and src.area == "shared" and dst.area == "feature":
        return "move the shared code out of the feature into shared/, or pass the value in"
    if dst is not None and dst.area == "entry":
        return "entry/ wires the parts: pass the value in"
    if src.layer == "domain":
        return "keep domain pure: move the call into adapters/ and reach it through ports.ts"
    if dst is None:
        return "move the call into adapters/ and reach it through ports.ts"
    if _other_feature(src, dst):
        return "import the other feature's domain or ports.ts, or move the shared code into shared/"
    if src.layer == "ports":
        return "keep ports.ts to interfaces over domain types: move the code that needs it into adapters/"
    return "name what you need in ports.ts and let entry/ pass the adapter in"
