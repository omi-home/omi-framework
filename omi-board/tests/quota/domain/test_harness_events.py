"""omi_board.quota.domain.harness_events: the rate_limit_event line of Claude Code, none from OpenCode."""
import json
import unittest
from pathlib import Path

from omi_board.quota.domain.harness_events import PARSERS, parse_claudecode_event, parse_opencode_event
from omi_board.shared.domain.harnesses import HARNESSES

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "rate_limit_event.jsonl"
EVENT = FIXTURE.read_text(encoding="utf-8").splitlines()[1]
FIVE_RESET = "2026-12-07T13:00:00.000Z"    # 1796648400
SEVEN_RESET = "2026-12-13T05:00:00.000Z"   # 1797138000


class HarnessEvents(unittest.TestCase):
    def test_parse_fixture_line(self):
        # Catches: a percent read as a fraction, epoch resets left as numbers, a window dropped.
        self.assertEqual(parse_claudecode_event(EVENT), [
            {"window": "five_hour", "utilization": 0.2, "resets_at": FIVE_RESET, "status": "allowed"},
            {"window": "seven_day", "utilization": 0.7, "resets_at": SEVEN_RESET, "status": "allowed"}])

    def test_parse_top_level_fallback(self):
        # Catches: an event without unifiedWindows ignored, so a hit limit is never seen.
        line = json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "rate_limited", "resetsAt": 1796648400, "rateLimitType": "five_hour"}})
        self.assertEqual(parse_claudecode_event(line), [
            {"window": "five_hour", "utilization": 1.0, "resets_at": FIVE_RESET, "status": "rate_limited"}])

    def test_parse_garbage_is_empty(self):
        # Catches: the undocumented event's parser raising on anything unexpected.
        for line in ("", "nope", "[1]", "null", '{"type":"result"}', '{"type":"rate_limit_event"}',
                     '{"type":"rate_limit_event","rate_limit_info":{"unifiedWindows":{"five_hour":3}}}',
                     '{"type":"rate_limit_event","rate_limit_info":{"unifiedWindows":{"five_hour":'
                     '{"utilization":"x","resetsAt":1e300,"status":"allowed"}}}}'):
            self.assertEqual(parse_claudecode_event(line), [], line)

    def test_opencode_harness(self):
        self.assertEqual(parse_opencode_event('{"type":"step_finish"}'), [])

    def test_every_harness_has_a_parser(self):
        self.assertEqual(set(PARSERS), set(HARNESSES))


if __name__ == "__main__":
    unittest.main()
