"""The changed paths a task's file lists do not name (pure)."""


def _covered(path: str, entries: tuple[str, ...]) -> bool:
    return any(path.startswith(e) if e.endswith("/") else path == e for e in entries)


def split_scope(changed: list[str], files: tuple[str, ...],
                auto_files: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """(outside, auto) in input order: the paths neither list covers, and those only `auto_files` covers.
    An entry ending in `/` covers everything below it."""
    rest = [p for p in changed if not _covered(p, files)]
    return ([p for p in rest if not _covered(p, auto_files)],
            [p for p in rest if _covered(p, auto_files)])
