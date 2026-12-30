"""Which quota reader reads each quota source. Adding a source is a new reader in SOURCES and its entry in
shared.domain.quota_sources.QUOTA_SOURCES (a test pins the same keys)."""
from .claude_subscription_api import ClaudeSubscriptionApi
from .huyide_key_usage_api import HuyideKeyUsageApi
from .opencode_go_usage_api import OpencodeGoUsageApi
from .revid_account_api import RevidAccountApi

SOURCES = {"claude-subscription": ClaudeSubscriptionApi, "revid-account": RevidAccountApi,
           "huyide-key-usage": HuyideKeyUsageApi, "opencode-go": OpencodeGoUsageApi}


class Readers:
    def __init__(self, quota, opener=None):
        self.quota, self.opener = quota, opener

    def reader_for(self, source: str | None):
        """The source's reader, or None when the account has no source (or the source has no active read)."""
        reader = SOURCES.get(source) if source is not None else None
        return None if reader is None else reader(self.quota, self.opener)
