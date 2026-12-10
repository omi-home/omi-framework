"""OpenCode harness: runs on OpenAI-compatible API accounts only. It has no subscription or quota stream."""
ACCOUNTS = frozenset({"api:openai-chat"})
EFFORTS = ("low", "medium", "high", "xhigh", "max")   # accepted and ignored in v1


def parse_quota_event(line: str) -> list[dict]:
    """OpenCode reports no quota windows."""
    return []
