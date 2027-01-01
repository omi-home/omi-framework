"""omi_board.profiles.domain.off_hours: the one written form, the end of an off time, and its label."""
from datetime import datetime, timedelta, timezone
import unittest

from omi_board.profiles.domain.off_hours import normal_off_hours, off_until, until_label
from omi_board.shared.domain.errors import BoardError

EXAMPLE = 'write them like "mon-fri 08:00-11:00,13:00-17:00"'


def _at(day, hour, minute=0, second=0, microsecond=0, tzinfo=None):
    return datetime(2027, 1, day, hour, minute, second, microsecond, tzinfo=tzinfo)


class NormalOffHours(unittest.TestCase):
    def _assert_why(self, value, why):
        with self.assertRaises(BoardError) as ctx:
            normal_off_hours(value)
        self.assertEqual(str(ctx.exception), f"off hours '{value}': {why}; {EXAMPLE}")

    def test_empty_or_none_means_no_off_hours(self):
        for value in (None, "", "  ", "none", "None"):
            with self.subTest(value=value):
                self.assertIsNone(normal_off_hours(value))

    def test_one_rule_in_written_form(self):
        self.assertEqual(normal_off_hours("Mon-Fri 8:00-11:00, 13:00-17:00"),
                         "mon-fri 08:00-11:00,13:00-17:00")

    def test_several_rules_in_written_form(self):
        self.assertEqual(normal_off_hours("daily 22:00-24:00,00:00-06:00;sat 9:00-10:00"),
                         "daily 22:00-24:00,00:00-06:00; sat 09:00-10:00")

    def test_spaces_and_upper_case_are_allowed(self):
        self.assertEqual(normal_off_hours("  DAILY 22:00-24:00 , 00:00-06:00 ; SAT 9:00-10:00  "),
                         "daily 22:00-24:00,00:00-06:00; sat 09:00-10:00")

    def test_rule_without_days_and_hours_is_refused(self):
        for value, rule in (("08:00-11:00", "08:00-11:00"), ("mon-fri", "mon-fri"),
                            ("mon 08:00", "mon 08:00"), ("mon 08:00-11:00;", "")):
            with self.subTest(value=value):
                self._assert_why(value, f"'{rule}' is not days and hours")

    def test_refusal_quotes_the_rule_as_given_trimmed(self):
        for value, rule in (("  Mon-Fri  ", "Mon-Fri"), ("MON-FRI", "MON-FRI")):
            with self.subTest(value=value):
                self._assert_why(value, f"'{rule}' is not days and hours")

    def test_unknown_day_is_refused(self):
        for value, bad in (("foo 08:00-11:00", "foo"), ("mon-foo 08:00-11:00", "foo"),
                           ("mon-tue-wed 08:00-09:00", "mon-tue-wed"), ("foo-mon 08:00-09:00", "foo")):
            with self.subTest(value=value):
                self._assert_why(value, f"unknown day '{bad}'")

    def test_bad_time_names_the_wrong_one(self):
        for value, bad in (("mon 08:00-25:00", "25:00"), ("mon 08:60-11:00", "08:60"),
                           ("mon 08:00-24:01", "24:01"), ("mon 8-11", "8"),
                           ("mon 08:00-09:00-10:00", "08:00-09:00-10:00")):
            with self.subTest(value=value):
                self._assert_why(value, f"'{bad}' is not a time")

    def test_range_must_end_after_it_starts(self):
        for value, span in (("mon-fri 11:00-08:00", "11:00-08:00"),
                            ("mon 08:00-08:00", "08:00-08:00")):
            with self.subTest(value=value):
                self._assert_why(value, f"{span} must end after it starts")

    def test_whole_week_is_refused(self):
        for value in ("daily 00:00-24:00", "mon-sun 00:00-12:00,12:00-24:00"):
            with self.subTest(value=value):
                self._assert_why(value, "they cover the whole week, turn the profile off instead")


class OffUntil(unittest.TestCase):
    WEEKDAY = "mon-fri 08:00-11:00,13:00-17:00"

    def test_outside_the_hours(self):
        for moment in (_at(4, 7, 59), _at(4, 11, 0), _at(4, 12, 59), _at(9, 9, 0)):
            with self.subTest(moment=moment):
                self.assertIsNone(off_until(self.WEEKDAY, moment))

    def test_end_is_the_same_throughout_an_off_time(self):
        for moment in (_at(4, 8, 0), _at(4, 10, 59, 59), _at(4, 10, 59, 59, 500000)):
            with self.subTest(moment=moment):
                self.assertEqual(off_until(self.WEEKDAY, moment), _at(4, 11, 0))
        self.assertEqual(off_until(self.WEEKDAY, _at(4, 13, 0)), _at(4, 17, 0))

    def test_over_midnight_and_back_to_monday(self):
        self.assertEqual(off_until("daily 22:00-24:00,00:00-06:00", _at(4, 23, 0)), _at(5, 6, 0))
        self.assertEqual(off_until("daily 22:00-24:00,00:00-06:00", _at(4, 5, 59)), _at(4, 6, 0))

    def test_weekend_rule_and_week_wrap(self):
        self.assertIsNone(off_until("sat-sun 00:00-24:00", _at(8, 23, 59)))
        self.assertEqual(off_until("sat-sun 00:00-24:00", _at(9, 10, 0)), _at(11, 0, 0))

    def test_day_range_over_the_end_of_the_week(self):
        self.assertEqual(off_until("fri-mon 00:00-24:00", _at(10, 12, 0)), _at(12, 0, 0))

    def test_overlapping_ranges_are_one(self):
        self.assertEqual(off_until("daily 08:00-12:00,10:00-14:00", _at(4, 9, 0)), _at(4, 14, 0))

    def test_no_off_hours(self):
        self.assertIsNone(off_until(None, _at(4, 9, 0)))

    def test_answer_keeps_the_tzinfo_of_moment(self):
        tz = timezone(timedelta(hours=7))
        result = off_until(self.WEEKDAY, _at(4, 8, 0, tzinfo=tz))
        self.assertEqual(result, _at(4, 11, 0, tzinfo=tz))
        self.assertEqual(result.tzinfo, tz)
        self.assertEqual(result.utcoffset(), timedelta(hours=7))


class UntilLabel(unittest.TestCase):
    def test_same_day_and_next_day(self):
        cases = [(_at(4, 11, 0), _at(4, 8, 0), "11:00"),
                 (_at(5, 6, 0), _at(4, 23, 0), "Tue 06:00"),
                 (_at(5, 0, 0), _at(4, 13, 0), "Tue 00:00")]
        for until, moment, want in cases:
            with self.subTest(until=until, moment=moment):
                self.assertEqual(until_label(until, moment), want)


if __name__ == "__main__":
    unittest.main()
