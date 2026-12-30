"""omi_board.quota.adapters.opencode_go_usage_api: the usage windows of an OpenCode Go plan, one GET."""
import io
import json
import unittest
import urllib.error

from omi_board.quota.adapters.opencode_go_usage_api import OpencodeGoUsageApi
from omi_board.shared.adapters.user_agent import user_agent
from omi_board.shared.domain.errors import BoardError

URL = "https://opencode.ai/inference/go/v1/usage"
NOW = "2026-12-30T10:00:00.000Z"
SECRET = "go-secret-0000"


def usage(**over):
    return {"rolling": {"status": "ok", "percent": 30, "resetsAt": "2026-12-30T15:00:00.000Z"},
            "weekly": {"status": "rate-limited", "percent": 100, "resetsAt": "2027-01-04T00:00:00.000Z"},
            "monthly": {"status": "ok", "percent": 62.5, "resetsAt": "2027-01-20T00:00:00.000Z"}, **over}


class _Response(io.BytesIO):
    def __enter__(self):
        return self


class Opener:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, req, timeout):
        self.calls.append(req)
        if isinstance(self.answer, Exception):
            raise self.answer
        return _Response(self.answer if isinstance(self.answer, bytes) else json.dumps(self.answer).encode())


def read(answer, url=URL):
    return OpencodeGoUsageApi(None, Opener(answer)).read_quota("go", SECRET, NOW, url)


def windows(answer):
    return [s["window"] for s in read(answer)[1]]


class OpencodeGoUsageApiTest(unittest.TestCase):
    def test_windows(self):
        # Catches: a window under the wrong name, percent kept as 0-100, or a limited window read as allowed.
        self.assertEqual(read({"usage": usage()}), ("endpoint", [
            {"window": "five_hour", "utilization": 0.3, "resets_at": "2026-12-30T15:00:00.000Z", "status": "allowed"},
            {"window": "weekly", "utilization": 1.0, "resets_at": "2027-01-04T00:00:00.000Z", "status": "rejected"},
            {"window": "monthly", "utilization": 0.625, "resets_at": "2027-01-20T00:00:00.000Z",
             "status": "allowed"}]))

    def test_request_has_our_user_agent(self):
        # Catches: Python's default agent, which Cloudflare refuses (error 1010), or a missing key.
        http = Opener({"usage": usage()})
        OpencodeGoUsageApi(None, http).read_quota("go", SECRET, NOW, URL)
        (request,) = http.calls
        self.assertEqual((request.full_url, request.get_method(), dict(request.header_items())),
                         (URL, "GET", {"Authorization": f"Bearer {SECRET}", "User-agent": user_agent()}))

    def test_missing_window_keeps_the_others(self):
        answer = usage()
        del answer["rolling"]
        self.assertEqual(windows({"usage": answer}), ["weekly", "monthly"])
        for window in (None, "soon", [1]):
            with self.subTest(window=window):
                self.assertEqual(windows({"usage": usage(weekly=window)}), ["five_hour", "monthly"])

    def test_percent_not_a_number_skips_that_window(self):
        for percent in ("30", None, True, float("nan"), float("inf")):
            with self.subTest(percent=percent):
                self.assertEqual(windows({"usage": usage(weekly={"status": "ok", "percent": percent})}),
                                 ["five_hour", "monthly"])

    def test_bad_reset_time_becomes_none(self):
        # Catches: one garbled or timezone-less time failing the whole read, or stored as text.
        for reset in (None, 5, "soon", "2026-12-30T15:00:00", "9999-12-31T23:59:59-05:00"):
            with self.subTest(reset=reset):
                samples = read({"usage": usage(rolling={"status": "ok", "percent": 1, "resetsAt": reset})})[1]
                self.assertEqual((samples[0]["window"], samples[0]["resets_at"]), ("five_hour", None))

    def test_no_usable_window_is_an_error(self):
        for bad in ({}, [1], {"usage": None}, {"usage": {}}, {"usage": {"rolling": {"status": "ok"}}}):
            with self.subTest(bad=bad), self.assertRaisesRegex(BoardError, "^opencode-go: no usage window"):
                read(bad)

    def test_not_json_is_an_error(self):
        with self.assertRaisesRegex(BoardError, "^opencode-go: "):
            read(b"<html>")

    def test_http_401_names_no_key(self):
        err = urllib.error.HTTPError(URL, 401, "bad " + SECRET, {}, io.BytesIO(SECRET.encode()))
        with self.assertRaises(BoardError) as caught:
            read(err)
        self.assertEqual(str(caught.exception), "opencode-go: HTTP 401")

    def test_url_must_be_https(self):
        # Catches: the key sent in clear text.
        for url in (None, "", "http://opencode.ai/inference/go/v1/usage"):
            http = Opener({"usage": usage()})
            with self.subTest(url=url), self.assertRaisesRegex(BoardError, "^opencode-go: "):
                OpencodeGoUsageApi(None, http).read_quota("go", SECRET, NOW, url)
            self.assertEqual(http.calls, [])


if __name__ == "__main__":
    unittest.main()
