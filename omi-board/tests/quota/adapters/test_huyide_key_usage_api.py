"""omi_board.quota.adapters.huyide_key_usage_api: a HuyIDE key's token quota, one POST."""
import io
import json
import unittest
import urllib.error

from omi_board.quota.adapters.huyide_key_usage_api import HuyideKeyUsageApi
from omi_board.shared.domain.errors import BoardError

URL = "https://www.huyide.pro/api/key-usage"
NOW = "2026-12-07T10:00:00.000Z"
SECRET = "hy-secret-0000"


def body(**over):
    data = {"ok": True, "isValid": True, "status": "active", "planTier": "api_token",
            "expiresAt": "2027-01-09T00:05:29.622Z", "name": "my-private-key-name",
            "quota": {"tokenLimit": 100000000, "tokensUsed": 41324095, "tokensRemaining": 58675905,
                      "bonusTokens": 0, "hourlyQuota": None, "weeklyQuota": None},
            "recent_requests": [{"model": "recent-secret-model"}]}
    data.update(over)
    return data


class _Response(io.BytesIO):
    def __enter__(self):
        return self


class Opener:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, req, timeout):
        self.calls.append((req.full_url, req.get_method(), dict(req.header_items()), json.loads(req.data), timeout))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def ok(data=None):
    data = body() if data is None else data
    return _Response(data if isinstance(data, bytes) else json.dumps(data).encode())


def read(answer, url=URL):
    return HuyideKeyUsageApi(None, Opener(answer)).read_quota("A", SECRET, NOW, url)


class HuyideKeyUsageApiTest(unittest.TestCase):
    def test_request_and_mapping(self):
        # Catches: a GET instead of a POST, a key missing from the body, or a field in the wrong balance slot.
        http = Opener(ok())
        source, samples = HuyideKeyUsageApi(None, http).read_quota("A", SECRET, NOW, URL)
        self.assertEqual(http.calls, [(URL, "POST", {"Content-type": "application/json"},
                                       {"key": SECRET, "days": 1, "recentLimit": 5, "timezone": "UTC"}, 15)])
        self.assertEqual((source, samples), ("endpoint", [
            {"shape": "balance", "amount": 58675905, "unit": "tokens", "limit": 100000000, "money": None,
             "currency": None, "plan": "api_token", "limits": {"per_minute": None, "concurrent": None},
             "expires_at": "2027-01-09T00:05:29.622Z"}]))
        for leaked in ("my-private-key-name", "recent-secret-model"):
            self.assertNotIn(leaked, str(samples))

    def test_bonus_tokens_raise_the_limit(self):
        data = body()
        data["quota"]["bonusTokens"] = 500
        self.assertEqual(read(ok(data))[1][0]["limit"], 100000500)

    def test_windows(self):
        # Catches: a window at its quota not resting the account, or utilization mis-divided.
        data = body()
        data["quota"].update(hourlyQuota=1000, hourlyUsed=950, hourlyResetAt="2026-12-07T11:00:00Z",
                             weeklyQuota=500, weeklyUsed=500, weeklyResetAt=1796640000)
        samples = read(ok(data))[1]
        self.assertEqual(samples[1], {"window": "hourly", "utilization": 0.95,
                                      "resets_at": "2026-12-07T11:00:00.000Z", "status": "allowed"})
        self.assertEqual((samples[2]["window"], samples[2]["utilization"], samples[2]["status"]),
                         ("weekly", 1.0, "rejected"))
        self.assertEqual(len(samples), 3)

    def test_refused_keys_hide_the_secret(self):
        for over in ({"isValid": False}, {"ok": False}, {"status": "expired"}):
            with self.subTest(over=over), self.assertRaisesRegex(BoardError, "^huyide: ") as caught:
                read(ok(body(**over)))
            self.assertNotIn(SECRET, str(caught.exception))

    def test_http_error_hides_secret_and_body(self):
        err = urllib.error.HTTPError(URL, 401, "bad " + SECRET, {}, io.BytesIO(b'{"key": "sk-z"}'))
        with self.assertRaises(BoardError) as caught:
            read(err)
        self.assertEqual(str(caught.exception), "huyide: HTTP 401")

    def test_bad_answers(self):
        for bad in (b"<html>", b"[1]", ok({"ok": True, "isValid": True, "status": "active"}),
                    ok(body(quota={"tokensRemaining": "many"})), ok(body(quota={"tokensRemaining": True})),
                    b'{"ok": true, "isValid": true, "status": "active", "quota": {"tokensRemaining": NaN}}',
                    b'{"ok": true, "isValid": true, "status": "active", "quota": {"tokensRemaining": Infinity}}'):
            with self.subTest(bad=bad), self.assertRaisesRegex(BoardError, "^huyide: "):
                read(_Response(bad) if isinstance(bad, bytes) else bad)

    def test_non_finite_or_mistyped_extras_become_none(self):
        raw = (b'{"ok": true, "isValid": true, "status": "active", "planTier": 7, "expiresAt": 5, "quota": '
               b'{"tokensRemaining": 10, "tokenLimit": Infinity, "hourlyQuota": NaN, "hourlyUsed": 1, '
               b'"weeklyQuota": 10, "weeklyUsed": Infinity}}')
        self.assertEqual(read(_Response(raw))[1], [
            {"shape": "balance", "amount": 10, "unit": "tokens", "limit": None, "money": None, "currency": None,
             "plan": None, "limits": {"per_minute": None, "concurrent": None}, "expires_at": None}])

    def test_url_must_be_https(self):
        for url in (None, "", "http://www.huyide.pro/api/key-usage"):
            http = Opener(ok())
            with self.subTest(url=url), self.assertRaisesRegex(BoardError, "^huyide: "):
                HuyideKeyUsageApi(None, http).read_quota("A", SECRET, NOW, url)
            self.assertEqual(http.calls, [])

    def test_timezone_less_or_non_iso_times_become_none(self):
        # Catches: a naive or garbled time stored as text, then compared wrongly with `now`.
        for expires, reset in (("2027-01-09", "soon"), ("2027-01-09T00:00:00", "2026-12-07T11:00:00"),
                                ("9999-12-31T23:59:59-05:00", "9999-12-31T23:59:59-05:00")):
            data = body(expiresAt=expires)
            data["quota"].update(hourlyQuota=10, hourlyUsed=1, hourlyResetAt=reset)
            with self.subTest(expires=expires, reset=reset):
                samples = read(ok(data))[1]
                self.assertIsNone(samples[0]["expires_at"])
                self.assertEqual(samples[1]["window"], "hourly")
                self.assertIsNone(samples[1]["resets_at"])
