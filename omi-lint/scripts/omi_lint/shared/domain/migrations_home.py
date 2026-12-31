"""The folder above a Go app's migrations, where a Go package may sit (pure)."""

_RESERVED = ("internal", "cmd")
_GLOB = ("*", "?", "[")


def migrations_home(app) -> str | None:
    """First folder of app.migrations when a Go package may sit directly in it."""
    if app.stack != "go" or not app.database or not app.migrations:
        return None
    parts = [p for p in app.migrations.replace("\\", "/").strip("/").split("/") if p]
    if len(parts) < 2:
        return None
    home = parts[0]
    if home in _RESERVED or any(c in home for c in _GLOB):
        return None
    return home


def in_migrations_home(app, rel: str) -> bool:
    """True when rel is a .go file directly in the app's migrations home."""
    home = migrations_home(app)
    if home is None:
        return False
    parts = rel.replace("\\", "/").split("/")
    return len(parts) == 2 and parts[0] == home and parts[1].endswith(".go")
