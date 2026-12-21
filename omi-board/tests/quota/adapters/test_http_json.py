"""omi_board.quota.adapters.http_json: number() and fetch_json() shared by the API readers."""
import io
import unittest
import urllib.error

from omi_board.quota.adapters.http_json import fetch_json, number
from omi_board.shared.domain.errors import BoardError


class _Response(io.BytesIO):
    def __enter__(self):
        return self


def opener_of(answer):
    def opener(req, timeout):
        if isinstance(answer, Exception):
            raise answer
        return _Response(answer)
    return opener


class Number(unittest.TestCase):
    def test_rejects_unusable_values(self):
        # Catches: a bool, NaN, a 400-digit int or an int beyond SQLite INTEGER getting through.
        for value in (True, float("nan"), 10**400, 2**63, -2**63 - 1, "6", None):
            self.assertIsNone(number(value), value)

    def test_keeps_usable_values(self):
        self.assertEqual(number(6), 6)
        self.assertEqual(number(1.5), 1.5)
        self.assertEqual(number(2**63 - 1), 2**63 - 1)


class FetchJson(unittest.TestCase):
    def fail(self, answer):
        with self.assertRaises(BoardError) as caught:
            fetch_json(opener_of(answer), object(), "x")
        return str(caught.exception)

    def test_returns_parsed_body(self):
        self.assertEqual(fetch_json(opener_of(b'{"a": 1}'), object(), "x"), {"a": 1})

    def test_failures_are_board_errors(self):
        self.assertEqual(self.fail(b"<html>"), "x: answer is not JSON")
        self.assertEqual(self.fail(urllib.error.HTTPError("https://x", 503, "m", {}, None)), "x: HTTP 503")
        self.assertEqual(self.fail(urllib.error.URLError(TimeoutError())), "x: request failed (TimeoutError)")
        self.assertEqual(self.fail(ConnectionResetError()), "x: request failed (ConnectionResetError)")


if __name__ == "__main__":
    unittest.main()
