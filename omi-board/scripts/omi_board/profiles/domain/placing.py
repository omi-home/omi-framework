"""Where a profile goes in its role + level (pure: the group rows and the pinned account's kind/price are data)."""


def default_position(group, pinned_kind, pinned_price) -> int:
    """After the last subscription-backed one (unpinned or pinned to a subscription) when the new one is such;
    else among the API-pinned ones by price ascending, an unknown price last, the newer after equal prices."""
    after_subs = max((i + 1 for i, r in enumerate(group) if r["kind"] in (None, "subscription")), default=0)
    if pinned_kind is None or pinned_kind == "subscription":
        return after_subs + 1
    if pinned_price is None:
        return len(group) + 1
    for i in range(after_subs, len(group)):
        if group[i]["price"] is None or group[i]["price"] > pinned_price:
            return i + 1
    return len(group) + 1


def place(names: list[str], name: str, position: int) -> tuple[list[str], int]:
    """The group order with `name` at `position` (1-based, clamped to the end) and the position it got."""
    names = [n for n in names if n != name]
    position = min(position, len(names) + 1)
    names.insert(position - 1, name)
    return names, position
