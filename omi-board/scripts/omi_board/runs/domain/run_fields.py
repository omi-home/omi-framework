"""Agent-run fields and pure pricing: what a run column is, skills validation, and the per-million cost."""
import json

from ...shared.domain.errors import BoardError

COLUMNS = ("slot", "profile", "harness", "model", "effort", "harness_session", "input_tokens", "output_tokens",
           "cache_read_tokens", "cache_creation_tokens", "cost_usd", "duration_ms", "outcome", "account", "skills")
TOKEN_COLUMNS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens")
_PRICE_COLUMNS = ("input", "output", "cache_read", "cache_write")


def skills_json(text: str) -> str:
    """`--skills` as stored: a JSON object of skill name -> count (normalised), else BoardError."""
    try:
        value = json.loads(text)
    except ValueError:
        raise BoardError(f"--skills '{text}' is not JSON") from None
    if not isinstance(value, dict) or not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0
                                              for n in value.values()):
        raise BoardError(f"--skills '{text}' must be a JSON object of skill name -> count")
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def price(tokens: dict, prices: dict) -> float | None:
    """Cost of a run from its account's per-million prices; None when unreported, tokenless or unpriced.

    `cost_usd` in `tokens` is the caller wiring's business: a reported cost wins, so the use case
    checks it before calling this.
    """
    if all(tokens.get(t) is None for t in TOKEN_COLUMNS):
        return None
    pairs = [(tokens.get(t), prices.get(p)) for t, p in zip(TOKEN_COLUMNS, _PRICE_COLUMNS)]
    if all(p is None for _, p in pairs):
        return None
    return sum((count or 0) * (p or 0) for count, p in pairs) / 1_000_000
