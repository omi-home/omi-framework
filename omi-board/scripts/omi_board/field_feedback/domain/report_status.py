def report_status(stored: str, fix_statuses: list[str]) -> str:
    """A report's status comes from its stored status and the statuses of the items that fix it."""
    if stored in ("done", "dismissed"):
        return stored
    if not fix_statuses or all(s == "cancelled" for s in fix_statuses):
        return "new"
    if any(s == "done" for s in fix_statuses) and all(s in ("done", "cancelled") for s in fix_statuses):
        return "done"
    return "planned"
