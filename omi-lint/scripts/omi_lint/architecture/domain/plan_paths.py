"""Plan check of one created path of a Go, React or Next.js app (pure)."""
from typing import Callable

from omi_lint.shared.domain.layer_table import LayerTable

from .go_layout import GO_LAYERS, go_expected_test, go_flat_fix, go_place, go_test_sources
from .go_layers import flat_fix as go_declared_flat_fix
from .go_layers import layer_of
from .web_layout import web_flat_fix, web_test_sources

PLAN_STACKS = ("go", "react", "nextjs")


def path_finding(stack: str, rel: str, exists: Callable[[str], bool],
                prefix: str = "", no_test: bool = False,
                layers: LayerTable | None = None) -> tuple[str, str] | None:
    """(problem, fix) of an app-relative created path, None when it is well placed.

    `exists` is true for an app-relative file on disk or created by the plan. `prefix` is the
    app's folder relative to the plan's repo (with a trailing `/`), put before named paths.
    `no_test` is true when the plan's bullet says `(no test: <reason>)`.
    `layers` is the app's declared table: `flat` comes from it, and a created source in any
    listed layer needs its `_test.go` as in the feature layout."""
    if stack == "go":
        fix = go_declared_flat_fix(layers, rel) if layers is not None else go_flat_fix(rel)
        sources = go_test_sources(rel)
        what = "Go file"
    elif stack in PLAN_STACKS:
        fix = web_flat_fix(rel, stack)
        sources = web_test_sources(rel)
        what = "file"
    else:
        return None
    if fix is not None:
        return f"{what} outside a layer folder: flat", fix
    if sources and not any(exists(s) for s in sources):
        return (f"test does not mirror an existing file (expected {' or '.join(prefix + s for s in sources)}): mirror",
                f"put the test beside its source, or create {prefix + sources[0]} in the plan")
    # shortcut: no source-to-test check for web, add it when a web plan hits this
    if stack == "go" and not no_test:
        if layers is not None:
            in_layer = layer_of(layers, rel) is not None
        else:
            place = go_place(rel)
            in_layer = bool(place and place.layer in GO_LAYERS)
        if in_layer:
            test = go_expected_test(rel)
            if test is not None:
                internal_test = test.removesuffix("_test.go") + "_internal_test.go"
                if not any(exists(t) for t in (test, internal_test)):
                    return missing_test(prefix + test)
    return None


def missing_test(expected: str) -> tuple[str, str]:
    """(problem, fix) of a layer module whose mirrored test is neither created nor on disk."""
    return (f"module without its mirrored test (expected {expected}): mirror",
            f"add - Create: {expected} to the task, or write (no test: <reason>) after the module's path")
