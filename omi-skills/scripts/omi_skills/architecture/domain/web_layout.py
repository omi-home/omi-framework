"""Where a React or Next.js file sits: area, feature, layer (pure)."""
import re
from dataclasses import dataclass

from ...shared.domain.stacks import NEXT_APP, TEST_DIRS, WEB_EXTS

WEB_LAYERS = ("model", "use-cases", "api", "components")
_LAYER_FIX = "{model,use-cases,api,components}"
_REACT_ENTRY = re.compile(r"^(main|App|index)\.(t|j)sx?$")
_NEXT_ENTRY = re.compile(r"^(middleware|instrumentation)\.(t|j)sx?$")
_TEST_FILE = re.compile(r"^(.+)\.(test|spec)\.(ts|tsx|js|jsx)$")
_CONFIG = re.compile(r"^[^/]+\.config\.(ts|js|mjs|cjs)$")


@dataclass(frozen=True)
class WebPlace:
    area: str  # entry, shared, ui or feature
    feature: str | None
    layer: str | None  # model, use-cases, api, components or None (flat)


def _parts(rel: str) -> list[str]:
    return [p for p in rel.removeprefix("./").split("/") if p]


def _strip_src(parts: list[str]) -> list[str]:
    return parts[1:] if parts[:1] == ["src"] else parts


def _is_dts(name: str) -> bool:
    return name.endswith(".d.ts")


def web_place(rel: str, stack: str) -> WebPlace | None:
    """App-relative file or folder -> WebPlace; None for config, `*.d.ts`, test folders and the rest."""
    parts = _parts(rel)
    if not parts or any(p in TEST_DIRS for p in parts[:-1]) or _is_dts(parts[-1]):
        return None
    if len(parts) == 1 and _CONFIG.match(parts[0]):
        return None
    rest = _strip_src(parts)
    if stack == "nextjs":
        if NEXT_APP.match("/".join(parts) + "/") or (len(rest) == 1 and _NEXT_ENTRY.match(rest[0])):
            return WebPlace("entry", None, None)
    elif stack == "react":
        if len(rest) == 1 and _REACT_ENTRY.match(rest[0]):
            return WebPlace("entry", None, None)
    else:
        return None
    if rest[:2] == ["components", "ui"]:
        return WebPlace("ui", None, None)
    if rest[:1] == ["shared"]:
        layer = rest[1] if len(rest) > 1 and rest[1] in WEB_LAYERS else None
        return WebPlace("shared", None, layer)
    if rest[:1] == ["features"] and len(rest) > 1:
        layer = rest[2] if len(rest) > 2 and rest[2] in WEB_LAYERS else None
        return WebPlace("feature", rest[1], layer)
    return None


def web_flat_fix(rel: str, stack: str) -> str | None:
    """None when the file is well placed, else where it goes."""
    parts = _parts(rel)
    if not parts or "e2e" in parts[:-1] or _is_dts(parts[-1]) or not parts[-1].endswith(WEB_EXTS):
        return None
    place = web_place(rel, stack)
    if place is None or place.area not in ("feature", "shared") or place.layer is not None:
        return None
    home = place.feature if place.area == "feature" else "shared"
    return f"move into {home}/{_LAYER_FIX}/"


def web_test_sources(rel: str) -> list[str]:
    """The sources one of which must sit beside a test; [] for no test or an exempt one."""
    parts = _parts(rel)
    m = _TEST_FILE.match(parts[-1]) if parts else None
    if not m or any(p in TEST_DIRS or p == "__tests__" for p in parts[:-1]):
        return []
    if _strip_src(parts)[:2] == ["components", "ui"]:
        return []
    base = "/".join(parts[:-1] + [m.group(1)])
    return [base + ext for ext in WEB_EXTS]

