"""The dependency rule for Go: what a layer may import (pure)."""
from .go_layout import GoPlace
from .library_rules import is_go_io


def _name(p: GoPlace) -> str:
    if p.area == "entry":
        return "cmd"
    if p.area == "platform":
        return "platform/domain" if p.layer == "domain" else "platform"
    tech = f"/{p.tech}" if p.tech else ""
    return f"{p.feature}/{p.layer or 'root'}{tech}"


def go_problem(src: GoPlace, package: str, dst: GoPlace | None) -> str | None:
    """None when the import is allowed, else the problem text."""
    if src.area == "entry":
        return None
    if dst is None:
        if src.layer in ("domain", "usecase") and is_go_io(package):
            return f"{_name(src)} imports {package} (I/O)"
        return None
    if src.area == "platform" and src.layer != "domain":
        if dst.area in ("feature", "entry"):
            return f"platform imports {_name(dst)}"
        return None
    if dst.area == "entry":
        return f"{_name(src)} imports cmd"
    if src.area == "platform" and dst.area == "feature":
        return f"platform/domain imports {_name(dst)}"
    if src.layer in ("domain", "usecase"):
        if dst.layer == "domain":
            return None
        if dst.layer == "usecase" and src.layer == "usecase" and dst.feature == src.feature:
            return None
        if dst.layer is None:
            return None
        return f"{_name(src)} imports {_name(dst)}"
    if src.layer == "adapter":
        if dst.area == "platform" or dst.layer == "domain" or dst.layer is None:
            return None
        if dst.feature != src.feature:
            return f"{_name(src)} imports {_name(dst)} (another feature)"
        if dst.layer == "usecase":
            return None
        if src.tech and dst.tech and src.tech != dst.tech:
            return f"{_name(src)} imports {_name(dst)} (another adapter)"
    return None


def go_fix(src: GoPlace, dst: GoPlace | None) -> str:
    """Where the code goes instead."""
    if dst is None:
        return "move the I/O into an adapter/<technology>/ folder behind a port in usecase/ports.go"
    if dst.area == "entry" and src.area == "platform":
        return "move the shared code out of cmd/ into platform/, cmd only wires"
    if dst.area == "entry":
        return "move the shared code out of cmd/ into the feature, cmd only wires"
    if src.area == "platform":
        if src.layer == "domain":
            return "move it into platform/domain/, or keep the feature's type out of platform"
        return "keep platform free of features: pass the value in from cmd/ or define it in platform"
    if dst.area == "platform":
        return "pass the value in through a port, or move the pure rule into platform/domain/"
    if src.feature != dst.feature:
        return "go through a port in usecase/ports.go and wire the other feature in cmd/, or share a domain type"
    if src.layer == "adapter" and dst.layer == "adapter":
        return "share through a port in usecase/ports.go, or wire both adapters in cmd/"
    if src.layer == "usecase":
        return "define an interface in usecase/ports.go and implement it in adapter/<technology>/"
    return "move the code that needs it into usecase/, or pass it in through a port"
