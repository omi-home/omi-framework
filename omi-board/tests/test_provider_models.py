"""omi_board.provider_models: list an account's model names from its provider, and `account models --fetch`."""
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.error
from unittest import mock

from helpers import PLUGIN, make_root, run_cli, run_cli_json
from omi_board import provider_models
from omi_board.shared.domain.errors import BoardError

KEY = "sk-secret-key-0000"


class _Response(io.BytesIO):
    status = 200


class FakeHttp:
    """An opener answering each request with the next body (a dict as JSON, bytes raw, an exception raised)."""
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, req, timeout):
        self.calls.append((req.full_url, {k.lower(): v for k, v in req.header_items()}, timeout))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return _Response(answer if isinstance(answer, bytes) else json.dumps(answer).encode())


def api(protocol, base_url, auth_header=None):
    return {"kind": "api", "protocol": protocol, "base_url": base_url, "auth_header": auth_header}


class Fetch(unittest.TestCase):
    def test_openai_chat_lists_data_ids(self):
        # Catches: a doubled /v1 or a trailing-slash //models, the wrong auth header, or unsorted duplicates.
        http = FakeHttp({"data": [{"id": "gpt-b"}, {"id": "gpt-a"}, {"id": "gpt-b"}]})
        names = provider_models.fetch(api("openai-chat", "https://revidapi.com/v1/"), KEY, opener=http)
        self.assertEqual(names, ["gpt-a", "gpt-b"])
        url, headers, timeout = http.calls[0]
        self.assertEqual((url, headers["authorization"], timeout),
                         ("https://revidapi.com/v1/models", f"Bearer {KEY}", 15))

    def test_openai_responses_lists_data_ids(self):
        # Catches: openai-responses treated as an unknown protocol, or given another path or header.
        http = FakeHttp({"data": [{"id": "gpt-r"}]})
        names = provider_models.fetch(api("openai-responses", "https://api.openai.com/v1"), KEY, opener=http)
        self.assertEqual(names, ["gpt-r"])
        url, headers, _ = http.calls[0]
        self.assertEqual((url, headers["authorization"]), ("https://api.openai.com/v1/models", f"Bearer {KEY}"))

    def test_anthropic_x_api_key_follows_pages(self):
        # Catches: an empty base not defaulting to api.anthropic.com, or only the first page read.
        http = FakeHttp({"data": [{"id": "claude-b"}], "has_more": True, "last_id": "claude-b"},
                        {"data": [{"id": "claude-a"}], "has_more": False, "last_id": "claude-a"})
        names = provider_models.fetch(api("anthropic-messages", None, "x-api-key"), KEY, opener=http)
        self.assertEqual(names, ["claude-a", "claude-b"])
        self.assertEqual([c[0] for c in http.calls], ["https://api.anthropic.com/v1/models",
                                                      "https://api.anthropic.com/v1/models?after_id=claude-b"])
        headers = http.calls[0][1]
        self.assertEqual((headers["x-api-key"], headers["anthropic-version"]), (KEY, "2023-06-01"))
        self.assertNotIn("authorization", headers)

    def test_anthropic_paging_stops_after_ten_pages(self):
        # Catches: a provider that always says has_more looping forever.
        page = {"data": [{"id": "m"}], "has_more": True, "last_id": "m"}
        http = FakeHttp(*[page] * 11)
        provider_models.fetch(api("anthropic-messages", "https://proxy.example", "bearer"), KEY, opener=http)
        self.assertEqual(len(http.calls), 10)
        self.assertEqual(http.calls[0][1]["authorization"], f"Bearer {KEY}")

    def test_subscription_uses_oauth_beta(self):
        # Catches: a subscription token sent without the OAuth beta header (spike S6).
        http = FakeHttp({"data": [{"id": "claude-haiku-4-5-20251001"}], "has_more": False})
        names = provider_models.fetch({"kind": "subscription", "protocol": None, "base_url": None,
                                       "auth_header": None}, KEY, opener=http)
        self.assertEqual(names, ["claude-haiku-4-5-20251001"])
        url, headers, _ = http.calls[0]
        self.assertEqual(url, "https://api.anthropic.com/v1/models")
        self.assertEqual((headers["authorization"], headers["anthropic-beta"], headers["anthropic-version"]),
                         (f"Bearer {KEY}", "oauth-2025-04-20", "2023-06-01"))

    def test_google_strips_models_prefix(self):
        http = FakeHttp({"models": [{"name": "models/gemini-2.5-pro"}, {"name": "models/gemini-2.5-flash"}]})
        names = provider_models.fetch(api("google", "https://generativelanguage.googleapis.com/v1beta"), KEY,
                                      opener=http)
        self.assertEqual(names, ["gemini-2.5-flash", "gemini-2.5-pro"])
        url, headers, _ = http.calls[0]
        self.assertEqual((url, headers["x-goog-api-key"]),
                         ("https://generativelanguage.googleapis.com/v1beta/models", KEY))

    def test_user_agent_sent(self):
        # Catches: urllib's default "Python-urllib/3.x" agent, which Cloudflare-fronted gateways refuse (error 1010).
        version = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
        self.assertEqual(provider_models.USER_AGENT, f"omi-board/{version}")
        http = FakeHttp({"data": [{"id": "gpt-a"}]})
        provider_models.fetch(api("openai-chat", "https://revidapi.com/v1"), KEY, opener=http)
        self.assertEqual(http.calls[0][1]["user-agent"], provider_models.USER_AGENT)

    def test_explicit_user_agent_kept(self):
        # Catches: the module agent overriding a caller's own User-Agent header.
        http = FakeHttp({"data": []})
        provider_models._get("https://x/models", {"User-Agent": "x/1"}, http)
        self.assertEqual(http.calls[0][1]["user-agent"], "x/1")

    def test_base_url_without_scheme_refused(self):
        # Catches: a base_url like "revidapi.com/v1" surfacing as "bad JSON" (urllib's ValueError) instead of naming it.
        http = FakeHttp()
        with self.assertRaisesRegex(BoardError, "base_url 'revidapi.com/v1' must start with http:// or https://"):
            provider_models.fetch(api("openai-chat", "revidapi.com/v1"), KEY, opener=http)
        self.assertEqual(http.calls, [])

    def test_errors_name_the_status_never_the_key(self):
        # Catches: an HTTP error, bad JSON or an odd shape escaping as a traceback, or the key in the message.
        unauthorized = urllib.error.HTTPError("https://x/models", 401, f"bad key {KEY}", {}, io.BytesIO(b""))
        cases = [(unauthorized, "could not fetch models: 401"),
                 (urllib.error.URLError("offline"), "could not fetch models: offline"),
                 (TimeoutError(), "could not fetch models: TimeoutError"),
                 (b"not json", "could not fetch models: bad JSON"),
                 ({"object": "list"}, "could not fetch models: unexpected answer")]
        for answer, message in cases:
            with self.assertRaises(BoardError) as caught:
                provider_models.fetch(api("openai-chat", "https://x"), KEY, opener=FakeHttp(answer))
            self.assertEqual(str(caught.exception), message)
            self.assertNotIn(KEY, str(caught.exception))


class NoRedirect(unittest.TestCase):
    def test_redirect_not_followed_with_the_secret(self):
        # Catches: urllib's default opener re-sending the Authorization header to wherever a 3xx points.
        seen = []

        class Redirecting(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get("Authorization")))
                self.send_response(302)
                self.send_header("Location", "/stolen/models")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Redirecting)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}/v1"
            with self.assertRaises(BoardError) as caught:
                provider_models.fetch(api("openai-chat", base), KEY)   # the default opener
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(str(caught.exception), "could not fetch models: 302")
        self.assertEqual(seen, [("/v1/models", f"Bearer {KEY}")])


class FetchCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        with mock.patch("sys.stdin", io.StringIO(KEY + "\n")):
            run_cli_json(self.root, "squad-config", "account", "add", "rv", "--kind", "api", "--protocol",
                         "openai-chat", "--base-url", "https://revidapi.com/v1", "--secret", "-")

    def tearDown(self):
        self._tmp.cleanup()

    def test_fetch_prints_names_and_saves_nothing(self):
        # Catches: --fetch saving the list, or the CLI holding the write lock while it waits on the network.
        http = FakeHttp({"data": [{"id": "gpt-b"}, {"id": "gpt-a"}]})
        with mock.patch.object(provider_models, "_open", http):
            code, out, _ = run_cli(self.root, "squad-config", "account", "models", "rv", "--fetch")
        self.assertEqual((code, out), (0, "gpt-a\ngpt-b\n"))
        self.assertEqual(http.calls[0][1]["authorization"], f"Bearer {KEY}")
        http = FakeHttp({"data": [{"id": "gpt-a"}]})
        with mock.patch.object(provider_models, "_open", http):
            data = run_cli_json(self.root, "squad-config", "account", "models", "rv", "--fetch")
        self.assertEqual(data, {"models": ["gpt-a"]})
        account = run_cli_json(self.root, "squad-config", "account", "list")[0]
        self.assertEqual(account["models"], [])

    def test_fetch_with_add_refused(self):
        code, _, err = run_cli(self.root, "squad-config", "account", "models", "rv", "--fetch", "--add", "x")
        self.assertEqual(code, 1)
        self.assertIn("--fetch", err)


if __name__ == "__main__":
    unittest.main()
