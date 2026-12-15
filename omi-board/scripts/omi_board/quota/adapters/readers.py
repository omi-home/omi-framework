"""Which quota reader reads an account of each provider. Adding a provider is a new reader in PROVIDERS."""
from .claude_subscription_api import ClaudeSubscriptionApi

PROVIDERS = {"claude-subscription": ClaudeSubscriptionApi}


class Readers:
    def __init__(self, quota, opener=None):
        self.quota, self.opener = quota, opener

    def reader_for(self, provider: str):
        """The provider's reader, or None when its provider has no active read."""
        reader = PROVIDERS.get(provider)
        return None if reader is None else reader(self.quota, self.opener)
