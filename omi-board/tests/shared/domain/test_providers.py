"""omi_board.shared.domain.providers: an account's provider and the subscription types."""
import unittest

from omi_board.shared.domain import providers


class Providers(unittest.TestCase):
    def test_provider_of(self):
        self.assertEqual(providers.provider_of({"kind": "subscription", "protocol": None}), "claude-subscription")
        self.assertEqual(providers.provider_of({"kind": "api", "protocol": "openai-chat"}), "api:openai-chat")

    def test_reader_providers_moved_to_the_quota_sources(self):
        self.assertFalse(hasattr(providers, "READER_PROVIDERS"))

    def test_subscription_types(self):
        subs = providers.subscriptions()
        self.assertEqual([s["id"] for s in subs], ["claude-subscription", "chatgpt-subscription", "google-ai-pro",
                                                   "glm-coding-plan", "kimi-subscription"])
        self.assertEqual([s["id"] for s in subs if s["supported"]], ["claude-subscription"])
        self.assertTrue(all("models" not in s for s in subs))


if __name__ == "__main__":
    unittest.main()
