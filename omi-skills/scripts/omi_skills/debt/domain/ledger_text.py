"""The ledger as text, grouped by file."""


def render(rows: list[dict]) -> str:
    if not rows:
        return "No shortcut debt. Clean ledger."
    out, current = [], None
    for r in rows:
        if r["path"] != current:
            current = r["path"]
            out.append(current)
        upgrade = f" upgrade: {r['upgrade']}." if r["upgrade"] else ""
        owner = f" owner: {r['owner']}." if r.get("owner") else ""
        tag = " [no-trigger]" if r["no_trigger"] else ""
        out.append(f"  {r['line']}: ceiling: {r['ceiling']}.{upgrade}{owner}{tag}")
    missing = sum(r["no_trigger"] for r in rows)
    out.append(f"{len(rows)} markers, {missing} with no trigger.")
    return "\n".join(out)
