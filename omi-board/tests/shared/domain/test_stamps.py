"""omi_board.shared.domain.stamps: the board's UTC stamp format."""
import unittest
from datetime import datetime, timezone

from omi_board.shared.domain.errors import BoardError
from omi_board.shared.domain.stamps import epoch, parse_stamp, stamp, utc_stamp


class Stamps(unittest.TestCase):
    def test_utc_stamp_converts_an_offset(self):
        self.assertEqual(utc_stamp("2026-12-15T14:10:00+07:00"), "2026-12-15T07:10:00.000Z")
        self.assertEqual(utc_stamp("2026-12-15T07:10:00.123456z"), "2026-12-15T07:10:00.123Z")

    def test_utc_stamp_refuses(self):
        with self.assertRaisesRegex(BoardError, "needs a timezone"):
            utc_stamp("2026-12-15T07:10:00")
        with self.assertRaisesRegex(BoardError, "is not ISO-8601"):
            utc_stamp("yesterday")

    def test_stamp_parse_and_epoch(self):
        moment = datetime(2026, 12, 7, 13, tzinfo=timezone.utc)
        self.assertEqual(stamp(moment), "2026-12-07T13:00:00.000Z")
        self.assertEqual(parse_stamp("2026-12-07T13:00:00.000Z"), moment)
        self.assertEqual(epoch(1796648400), "2026-12-07T13:00:00.000Z")
        for bad in (None, True, "1796648400", 1e300):
            self.assertIsNone(epoch(bad), bad)


if __name__ == "__main__":
    unittest.main()
