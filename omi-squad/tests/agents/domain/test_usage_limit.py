"""Usage-limit reset stamp parsing (agents/domain/usage_limit)."""
import helpers  # noqa: F401
import unittest

from omi_squad.agents.domain import usage_limit


class ResetStamp(unittest.TestCase):
    def test_reset_time_is_local_and_ahead(self):
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone(timedelta(hours=1)))
        self.assertEqual(usage_limit.reset_stamp("3:45pm", now), "2026-12-08T14:45:00Z")   # 15:45 local passed: tomorrow
        self.assertEqual(usage_limit.reset_stamp("6pm", now), "2026-12-07T17:00:00Z")
        self.assertEqual(usage_limit.reset_stamp("17:30", now), "2026-12-07T16:30:00Z")
        self.assertEqual(usage_limit.reset_stamp("7pm (UTC)", now), "2026-12-07T19:00:00Z")
        self.assertEqual(usage_limit.reset_stamp(None, now), "2026-12-07T16:00:00Z")      # none: +1 h
        self.assertEqual(usage_limit.reset_stamp("soon", now), "2026-12-07T16:00:00Z")

    def test_reset_with_weekday_is_that_weekday(self):
        # Catches: a weekly limit ("resets Mon 12:00am") resting the account only until the next midnight.
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone(timedelta(hours=1)))   # Monday
        self.assertEqual(usage_limit.reset_stamp("Thu 12:00am", now), "2026-12-09T23:00:00Z")   # Thursday 00:00 local
        self.assertEqual(usage_limit.reset_stamp("Wed 9am (UTC)", now), "2026-12-09T09:00:00Z")
        self.assertEqual(usage_limit.reset_stamp("Mon 12:00am", now), "2026-12-13T23:00:00Z")   # today's passed: next Monday
        self.assertEqual(usage_limit.reset_stamp("Monday 6pm", now), "2026-12-07T17:00:00Z")    # today, still ahead

    def test_reset_zone_name_is_not_a_weekday(self):
        # Catches: "Monaco" or "Montreal" in the zone read as Monday, resting the account a week instead of a day.
        from datetime import datetime, timedelta, timezone
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo("America/Montreal")
        except ZoneInfoNotFoundError:
            self.skipTest("no zone data on this host (install tzdata); reset_stamp falls back to local time")
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone(timedelta(hours=1)))   # Monday
        self.assertEqual(usage_limit.reset_stamp("3pm (Europe/Monaco)", now), "2026-12-08T14:00:00Z")   # passed: tomorrow
        self.assertEqual(usage_limit.reset_stamp("Mon 12:00am (America/Montreal)", now), "2026-12-14T05:00:00Z")

    def test_reset_stamp_iso_days_ahead(self):
        # Catches: a weekly or monthly Go limit read as a time of day, resting the account until tomorrow at most.
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone(timedelta(hours=1)))
        self.assertEqual(usage_limit.reset_stamp("2026-12-31T09:30:00.000Z", now), "2026-12-31T09:30:00Z")
        self.assertEqual(usage_limit.reset_stamp("2026-12-31T09:30:00+02:00", now), "2026-12-31T07:30:00Z")

    def test_reset_stamp_iso_in_the_past_is_one_hour(self):
        # Catches: an account rested until a moment that has passed, so the next pick takes it again at once.
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone(timedelta(hours=1)))
        self.assertEqual(usage_limit.reset_stamp("2026-12-07T14:59:00Z", now), "2026-12-07T16:00:00Z")
        self.assertEqual(usage_limit.reset_stamp("2026-12-07T15:00:00Z", now), "2026-12-07T16:00:00Z")   # this moment

    def test_reset_stamp_iso_without_a_zone_is_unreadable(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc)
        self.assertEqual(usage_limit.reset_stamp("2026-12-31T09:30:00", now), "2026-12-07T17:00:00Z")


if __name__ == '__main__':
    unittest.main()
