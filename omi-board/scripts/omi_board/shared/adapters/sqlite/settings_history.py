"""The settings history: one settings_events row per changed field of a setting, account or profile."""
_HISTORY = 20


def log_change(conn, actor, entity, name, field, old, new, always=False) -> None:
    if old == new and not always:
        return
    conn.execute("INSERT INTO settings_events(actor, entity, name, field, old_value, new_value) VALUES (?,?,?,?,?,?)",
                 (actor, entity, name, field, None if old is None else str(old), None if new is None else str(new)))
