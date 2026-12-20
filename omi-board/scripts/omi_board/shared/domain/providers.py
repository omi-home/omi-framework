"""Providers: where an account comes from (a subscription type, or an API protocol), and the subscription types."""
from collections.abc import Mapping

# (id, label, harness, supported) in display order. An unsupported type is only an entry: no module, no code path.
SUBSCRIPTIONS = tuple(dict(zip(("id", "label", "harness", "supported"), t)) for t in (
    ("claude-subscription", "Claude Pro / Max", "claudecode", True),
    ("chatgpt-subscription", "ChatGPT Plus / Pro", "codex", False),
    ("google-ai-pro", "Google AI Pro", "gemini-cli", False),
    ("glm-coding-plan", "GLM Coding Plan", "claudecode", False),
    ("kimi-subscription", "Kimi", "claudecode", False)))

# The providers with an active quota reader; quota.adapters.readers.PROVIDERS has the same keys (a test pins it).
READER_PROVIDERS = ("claude-subscription",)


def provider_of(account: Mapping) -> str:
    return "claude-subscription" if account["kind"] == "subscription" else f"api:{account['protocol']}"


def subscriptions() -> list[dict]:
    return [dict(s) for s in SUBSCRIPTIONS]
