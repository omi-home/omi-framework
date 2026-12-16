"""The quota event lines each harness writes to its stream: one parser per harness, never raising."""
import json

from .claude_usage import sample


def parse_claudecode_event(line: str) -> list[dict]:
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
    return [s for s in (sample(w, d) for w, d in pairs if isinstance(w, str)) if s is not None]


def parse_opencode_event(line: str) -> list[dict]:
    """OpenCode reports no quota windows."""
    return []


PARSERS = {"claudecode": parse_claudecode_event, "opencode": parse_opencode_event}
