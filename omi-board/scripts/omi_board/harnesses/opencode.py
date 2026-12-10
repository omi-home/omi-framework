"""OpenCode harness: runs on OpenAI-compatible API accounts only. It has no subscription, quota stream or model list."""
ACCOUNTS = frozenset({"api:openai-chat"})
MODELS: dict = {}
EFFORTS = ("low", "medium", "high", "xhigh", "max")   # accepted and ignored in v1


def parse_quota_event(line: str) -> list[dict]:
    """OpenCode reports no quota windows."""
    return []
