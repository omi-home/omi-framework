"""Plan check of one created path of a Go, React or Next.js app (pure)."""
from typing import Callable

from .go_layout import go_flat_fix, go_test_source
from .web_layout import web_flat_fix, web_test_sources

PLAN_STACKS = ("go", "react", "nextjs")


def path_finding(stack: str, rel: str, exists: Callable[[str], bool],
                prefix: str = "") -> tuple[str, str] | None:
    """(problem, fix) of an app-relative created path, None when it is well placed.

    `exists` is true for an app-relative file on disk or created by the plan. `prefix` is the
    app's folder relative to the plan's repo (with a trailing `/`), put before named paths."""
    if stack == "go":
        fix = go_flat_fix(rel)
        sources = [s] if (s := go_test_source(rel)) else []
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
    return None
