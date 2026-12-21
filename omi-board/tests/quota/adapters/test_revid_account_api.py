"""omi_board.quota.adapters.revid_account_api: the revid key's balance, one GET."""
import io
import json
import unittest
import urllib.error

from omi_board.quota.adapters.revid_account_api import RevidAccountApi
from omi_board.shared.domain.errors import BoardError

URL = "https://revidapi.com/v1/account"
NOW = "2026-12-07T10:00:00.000Z"
SECRET = "rv-secret-0000"
BODY = {"credits": 1494.8096, "value_vnd": 83410, "goi": "basic", "rate_per_minute": 6, "rate_concurrent": 2,
        "email": "x@y", "api_key": "sk-z"}


class _Response(io.BytesIO):
    status = 200

    def __enter__(self):
        return self


class Opener:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, req, timeout):
        self.calls.append((req.full_url, dict(req.header_items()), timeout, req.get_method()))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def ok(body=BODY):
    return _Response(json.dumps(body).encode() if not isinstance(body, bytes) else body)


class RevidAccountApiTest(unittest.TestCase):
    def test_request_and_mapping(self):
        # Catches: a lost bearer header or timeout, or a field mapped to the wrong balance slot.
        http = Opener(ok())
        source, samples = RevidAccountApi(None, http).read_quota("A", SECRET, NOW, URL)
        self.assertEqual(http.calls, [(URL, {"Authorization": f"Bearer {SECRET}"}, 15, "GET")])
        self.assertEqual((source, samples), ("endpoint", [
            {"shape": "balance", "amount": 1494.8096, "unit": "credits", "limit": None, "money": 83410,
             "currency": "VND", "plan": "basic", "limits": {"per_minute": 6, "concurrent": 2}, "expires_at": None}]))
        self.assertNotIn("x@y", str(samples))
        self.assertNotIn("sk-z", str(samples))

    def test_http_error_hides_secret_and_body(self):
        err = urllib.error.HTTPError(URL, 401, "bad " + SECRET, {}, io.BytesIO(b'{"api_key": "sk-z"}'))
        with self.assertRaises(BoardError) as caught:
            RevidAccountApi(None, Opener(err)).read_quota("A", SECRET, NOW, URL)
        self.assertEqual(str(caught.exception), "revid: HTTP 401")

    def test_bad_answers(self):
        for body in (b"<html>", ok({"credits": "many"}), ok({"email": "x@y"}), ok({"credits": True}), ok([1]),
                     b'{"credits": NaN}', b'{"credits": Infinity}', b'{"credits": -Infinity}'):
            with self.subTest(body=body), self.assertRaisesRegex(BoardError, "^revid: "):
                RevidAccountApi(None, Opener(body if isinstance(body, _Response) else _Response(body))).read_quota(
                    "A", SECRET, NOW, URL)

    def test_odd_extra_fields_become_none(self):
        # Catches: a dict plan or a string money reaching the balance row.
        body = {"credits": 1, "goi": {"a": 1}, "value_vnd": "83410", "rate_per_minute": float("inf"),
                "rate_concurrent": True}
        _, (sample,) = RevidAccountApi(None, Opener(ok(body))).read_quota("A", SECRET, NOW, URL)
        self.assertEqual((sample["plan"], sample["money"], sample["limits"]),
                         (None, None, {"per_minute": None, "concurrent": None}))

    def test_refuses_a_missing_or_plain_http_url(self):
        # Catches: the bearer secret sent over http or to None.
        for url in (None, "", "http://revidapi.com/v1/account"):
            http = Opener(ok())
            with self.subTest(url=url), self.assertRaisesRegex(BoardError, "^revid: no account URL"):
                RevidAccountApi(None, http).read_quota("A", SECRET, NOW, url)
            self.assertEqual(http.calls, [])

    def test_offline(self):
        with self.assertRaisesRegex(BoardError, "^revid: request failed"):
            RevidAccountApi(None, Opener(urllib.error.URLError(SECRET))).read_quota("A", SECRET, NOW, URL)

    def test_oversized_rate_is_dropped(self):
        # Catches: an int over SQLite INTEGER reaching the store and raising there.
        _, samples = RevidAccountApi(None, Opener(ok({"credits": 1, "rate_per_minute": 2**64}))).read_quota(
            "a", SECRET, NOW, url=URL)
        self.assertIsNone(samples[0]["limits"]["per_minute"])


if __name__ == "__main__":
    unittest.main()
