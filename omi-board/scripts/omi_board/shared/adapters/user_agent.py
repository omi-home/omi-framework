"""The User-Agent the board's own HTTP reads send."""
import functools
import json
from pathlib import Path


@functools.cache
def user_agent() -> str:
    # urllib's default agent ("Python-urllib/3.x") is refused by Cloudflare-fronted gateways (error 1010).
    # Computed on first fetch, so importing this module (as the CLI does) reads no plugin.json.
    return "omi-board/" + json.loads(
        (Path(__file__).resolve().parents[4] / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
