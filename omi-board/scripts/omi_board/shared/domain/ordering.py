"""Where a name goes in an ordered list (pure)."""


def place(names: list[str], name: str, position: int) -> tuple[list[str], int]:
    """The group order with `name` at `position` (1-based, clamped to the end) and the position it got."""
    names = [n for n in names if n != name]
    position = min(position, len(names) + 1)
    names.insert(position - 1, name)
    return names, position
