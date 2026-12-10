"""Providers: where an account's quota comes from. One module per supported provider."""
from collections.abc import Mapping

from . import claude_subscription

PROVIDERS = {"claude-subscription": claude_subscription}

# (id, label, harness, supported) in display order. An unsupported type is only an entry: no module, no code path.
SUBSCRIPTIONS = tuple(dict(zip(("id", "label", "harness", "supported"), t)) for t in (
    ("claude-subscription", "Claude Pro / Max", "claudecode", True),
    ("chatgpt-subscription", "ChatGPT Plus / Pro", "codex", False),
    ("google-ai-pro", "Google AI Pro", "gemini-cli", False),
    ("glm-coding-plan", "GLM Coding Plan", "claudecode", False),
    ("kimi-subscription", "Kimi", "claudecode", False)))


def provider_of(account: Mapping) -> str:
    return "claude-subscription" if account["kind"] == "subscription" else f"api:{account['protocol']}"


def subscriptions() -> list[dict]:
    from .. import harnesses
    return [{**s, "models": list(harnesses.HARNESSES[s["harness"]].MODELS[s["id"]]) if s["supported"] else []}
            for s in SUBSCRIPTIONS]
