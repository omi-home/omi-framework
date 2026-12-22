"""The command that picks up an item whose run died (pure; the caller reads the run folder's names)."""

ORPHAN_STAGES = ("running", "fixing", "gate", "review")


def resume_command(item: dict, names: list[str]) -> str:
    """`names` are the `fix-*.md` files of the item's run folder (only read for a fixing item)."""
    key = item["key"]
    if "quality-control" in (item.get("labels") or []):
        return f"omi_squad.py quality-control {item.get('repo') or ''}"
    numbered = [(int(n[4:-3]), n) for n in names if n[4:-3].isdigit()] if item["stage"] == "fixing" else []
    if numbered:
        return f"omi_squad.py fix {key} .omi/squad/runs/{key}/{max(numbered)[1]}"
    return f"omi_squad.py gate {key}"
