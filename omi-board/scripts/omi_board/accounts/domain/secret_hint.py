def hint(plain: str) -> str:
    """ASCII "..." + the last 4 characters; just "..." when the secret is shorter than 8 (4 would give away too much).

    ASCII only: a Windows console decoding UTF-8 as cp1252 shows a non-ASCII ellipsis as mojibake.
    """
    return "..." + plain[-4:] if len(plain) >= 8 else "..."
