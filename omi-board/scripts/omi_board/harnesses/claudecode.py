"""Claude Code harness: the accounts it can run on, its models and efforts, and its `rate_limit_event` line."""
import json

from ..providers import claude_subscription

ACCOUNTS = frozenset({"claude-subscription", "api:anthropic-messages"})
MODELS = {"claude-subscription": ("sonnet", "opus", "haiku")}
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def parse_quota_event(line: str) -> list[dict]:
    """One sample per window of a `rate_limit_event` stream-json line; [] for any other line. Never raises."""
    try:
        data = json.loads(line)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("type") != "rate_limit_event":
        return []
    info = data.get("rate_limit_info")
    if not isinstance(info, dict):
        return []
    windows = info.get("unifiedWindows")
    pairs = windows.items() if isinstance(windows, dict) else [(info.get("rateLimitType"), info)]
    return [s for s in (claude_subscription.sample(w, d) for w, d in pairs if isinstance(w, str)) if s is not None]
