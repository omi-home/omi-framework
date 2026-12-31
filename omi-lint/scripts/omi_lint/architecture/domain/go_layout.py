"""Where a Go file or package sits: area, feature, layer, technology (pure)."""
import re
from dataclasses import dataclass

GO_LAYERS = ("domain", "usecase", "adapter")
_EXEMPT_TESTS = ("main_test.go", "export_test.go", "helpers_test.go")
_NO_TEST_NAMES = ("ports.go", "doc.go")
_GENERATED = (".gen.go", "_gen.go", ".sql.go", ".pb.go")
_BUILD_TAG = re.compile(r"^//go:build ")


@dataclass(frozen=True)
class GoPlace:
    area: str  # entry, platform or feature
    feature: str | None
    layer: str | None  # domain, usecase, adapter or None (flat)
    tech: str | None = None  # folder under adapter/


def _parts(rel: str) -> list[str]:
    return [p for p in rel.removeprefix("./").split("/") if p]


def go_place(rel: str) -> GoPlace | None:
    """App-relative file or package folder -> GoPlace, or None outside cmd/ and internal/."""
    parts = _parts(rel)
    if not parts:
        return None
    if parts[0] == "cmd":
        return GoPlace("entry", None, None)
    if parts[0] != "internal" or len(parts) < 2 or parts[1].endswith(".go"):
        return None
    feature, rest = parts[1], parts[2:]
    if feature == "platform":
        layer = "domain" if rest[:1] == ["domain"] else "adapter"
        return GoPlace("platform", None, layer)
    layer = rest[0] if rest and rest[0] in GO_LAYERS else None
    tech = None
    if layer == "adapter" and len(rest) > 1 and not rest[1].endswith(".go"):
        tech = rest[1]
    return GoPlace("feature", feature, layer, tech)


def go_flat_fix(rel: str) -> str | None:
    """None when the file is well placed, else where it goes."""
    parts = _parts(rel)
    if parts[:1] != ["internal"] or not parts[-1].endswith(".go") or "e2e" in parts[:-1]:
        return None
    if len(parts) >= 3 and parts[1] != "platform" and parts[2] not in GO_LAYERS:
        return f"move into {parts[1]}/{{domain,usecase,adapter/<technology>}}/"
    if len(parts) == 4 and parts[1] != "platform" and parts[2] == "adapter":
        return f"move into {parts[1]}/adapter/<technology>/"
    return None


def go_test_sources(rel: str) -> list[str]:
    """The sources one of which must sit beside a `_test.go` file; [] for no test or an exempt one."""
    parts = _parts(rel)
    name = parts[-1] if parts else ""
    if not name.endswith("_test.go") or name in _EXEMPT_TESTS:
        return []
    if name.startswith("fake_") or "e2e" in parts[:-1]:
        return []
    base = name.removesuffix("_test.go")
    sources = [base]
    if base.endswith("_internal") and (short := base.removesuffix("_internal")):
        sources.append(short)
    return ["/".join(parts[:-1] + [s + ".go"]) for s in sources]


def has_build_tag(text: str) -> bool:
    """True when a `//go:build ` line comes before `package`."""
    for line in text.splitlines():
        if line.startswith("package ") or line == "package":
            return False
        if _BUILD_TAG.match(line.rstrip()):
            return True
    return False


def go_expected_test(rel: str) -> str | None:
    """The `_test.go` beside a source; None for a test or an exempt file."""
    parts = _parts(rel)
    name = parts[-1] if parts else ""
    if not name.endswith(".go") or name.endswith("_test.go"):
        return None
    if name in _NO_TEST_NAMES or name.endswith(_GENERATED):
        return None
    return "/".join(parts[:-1] + [name.removesuffix(".go") + "_test.go"])
