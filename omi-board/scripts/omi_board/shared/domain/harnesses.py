"""Harnesses: the agent CLIs a squad profile can run, the account providers each runs on, and its efforts."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Harness:
    ACCOUNTS: frozenset
    EFFORTS: tuple


HARNESSES = {
    "claudecode": Harness(ACCOUNTS=frozenset({"claude-subscription", "api:anthropic-messages"}),
                          EFFORTS=("low", "medium", "high", "xhigh", "max")),
    # OpenCode runs on OpenAI-compatible API accounts only; it has no subscription or quota stream.
    "opencode": Harness(ACCOUNTS=frozenset({"api:openai-chat"}),
                        EFFORTS=("low", "medium", "high", "xhigh", "max")),   # accepted and ignored in v1
}


def describe() -> dict:
    return {name: {"accounts": sorted(h.ACCOUNTS), "efforts": list(h.EFFORTS)} for name, h in HARNESSES.items()}
