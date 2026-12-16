"""omi_board.quota.domain.claude_usage: a window's sample, the rate-limit headers, when to ask the endpoint again."""
import unittest

from omi_board.quota.domain.claude_usage import parse_ratelimit_headers, parse_usage_response, retry_at, sample

NOW = "2026-12-07T10:00:00.000Z"


class ClaudeUsage(unittest.TestCase):
    def test_sample_of_a_hit_limit_without_number_is_full(self):
        # Catches: a rejected window without `utilization` dropped, so it never rests the account.
        self.assertEqual(sample("seven_day_opus", {"status": "rejected"}),
                         {"window": "seven_day_opus", "utilization": 1.0, "resets_at": None, "status": "rejected"})
        self.assertIsNone(sample("five_hour", {"status": "allowed"}))
        self.assertIsNone(sample("five_hour", {"utilization": True, "status": "allowed"}))
        self.assertIsNone(sample("five_hour", 3))

    def test_headers_skip_a_window_with_a_bad_number(self):
        # Catches: one malformed header losing the other window, or raising.
        headers = {"anthropic-ratelimit-unified-5h-utilization": "x",
                   "anthropic-ratelimit-unified-5h-status": "allowed",
                   "anthropic-ratelimit-unified-7d-utilization": "0.5",
                   "anthropic-ratelimit-unified-7d-status": "allowed",
                   "anthropic-ratelimit-unified-7d-reset": "1797138000"}
        self.assertEqual(parse_ratelimit_headers(headers), [
            {"window": "seven_day", "utilization": 0.5, "resets_at": "2026-12-13T05:00:00.000Z", "status": "allowed"}])

    def test_usage_response_has_no_known_field(self):
        self.assertEqual(parse_usage_response({"five_hour": {"utilization": 0.5}}), [])

    def test_retry_at(self):
        # Catches: a 429 without a usable Retry-After asking the endpoint again at once.
        self.assertEqual(retry_at(NOW, {"Retry-After": "60"}), "2026-12-07T10:01:00.000Z")
        self.assertEqual(retry_at(NOW, {"Retry-After": "soon"}), "2026-12-07T11:00:00.000Z")
        self.assertEqual(retry_at(NOW, None), "2026-12-07T11:00:00.000Z")


if __name__ == "__main__":
    unittest.main()
