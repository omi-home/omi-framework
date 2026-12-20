"""`squad-config account` CLI: secrets by stdin only, account models, --fetch."""
import io
import json
import tempfile
import unittest
from unittest import mock

from helpers import make_root, run_cli, run_cli_json
from omi_board.accounts.adapters import model_catalog_http

SECRET = "sk-abc12345"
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


def with_stdin(text, fn, *args):
    with mock.patch("sys.stdin", io.StringIO(text)):
        return fn(*args)


class SquadConfigCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def add_x(self, on=True):
        out = with_stdin(SECRET + "\n", run_cli_json, self.root, "squad-config", "account", "add", "x",
                         "--kind", "subscription", "--secret", "-")
        run_cli_json(self.root, "squad-config", "account", "models", "x", "--add", "sonnet", "--add", "opus",
                     "--add", "haiku")
        run_cli_json(self.root, "squad-config", "account", "edit", "x", "--enable")
        for p in (("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low") if on else ()):
            run_cli_json(self.root, "squad-config", "profile", "edit", p, "--enable")
        return out

    def test_quota_source_set_and_cleared(self):
        self.assertEqual(self.add_x(on=False)["quota_source"], "claude-subscription")
        out = run_cli_json(self.root, "squad-config", "account", "edit", "x", "--quota-source", "none")
        self.assertIsNone(out["quota_source"])
        code, stdout, _ = run_cli(self.root, "squad-config", "account", "edit", "x", "--quota-source", "none",
                                  "--json")
        self.assertEqual(code, 0)
        self.assertIn('"quota_source": null', stdout)
        out = run_cli_json(self.root, "squad-config", "account", "edit", "x", "--quota-source", "claude-subscription")
        self.assertEqual(out["quota_source"], "claude-subscription")
        code, _, err = run_cli(self.root, "squad-config", "account", "edit", "x", "--min-balance", "5")
        self.assertNotEqual(code, 0)
        self.assertIn("min_balance needs a balance quota source", err)
        code, _, err = run_cli(self.root, "squad-config", "account", "add", "k", "--kind", "api",
                               "--protocol", "openai-chat", "--base-url", "https://k.example/v1",
                               "--quota-source", "claude-subscription")
        self.assertNotEqual(code, 0)
        self.assertIn("is for subscription accounts, not api", err)
        self.assertIsNone(run_cli_json(self.root, "squad-config", "account", "add", "k", "--kind", "api",
                                       "--protocol", "openai-chat", "--base-url", "https://k.example/v1")["quota_source"])

    def test_add_subscription_says_it_is_off_until_it_has_models(self):
        code, out, err = with_stdin(SECRET + "\n", run_cli, self.root, "squad-config", "account", "add", "x",
                                    "--kind", "subscription", "--secret", "-")
        self.assertEqual(code, 0, err)
        self.assertIn("x is off until it has models and is enabled", out)

    def test_add_with_stdin_secret_shows_only_hint(self):
        # Catches: the secret echoed by add/show, or not read from stdin at all.
        added = self.add_x()
        self.assertNotIn(SECRET, json.dumps(added))
        code, out, err = run_cli(self.root, "squad-config", "show", "--json")
        self.assertEqual(code, 0, err)
        self.assertNotIn(SECRET, out)
        account = json.loads(out)["accounts"][0]
        self.assertEqual((account["name"], account["secret_hint"], account["has_secret"]), ("x", "...2345", True))
        self.assertNotIn(SECRET, run_cli(self.root, "squad-config", "account", "list")[1])

    def test_account_secret_prints_exactly_the_secret(self):
        self.add_x()
        code, out, _ = run_cli(self.root, "squad-config", "account", "secret", "x")
        self.assertEqual((code, out), (0, SECRET + "\n"))
        self.assertEqual(run_cli_json(self.root, "squad-config", "account", "secret", "x"), {"secret": SECRET})

    def test_secret_in_argv_refused(self):
        # Catches: a secret accepted on the command line, where ps and shell history see it.
        code, out, err = run_cli(self.root, "squad-config", "account", "add", "x", "--kind", "subscription",
                                 "--secret", "sk-abc")
        self.assertEqual(code, 1)
        self.assertNotIn("sk-abc", out + err)
        self.assertEqual(run_cli_json(self.root, "squad-config", "show")["accounts"], [])

    def test_empty_stdin_secret_refused(self):
        # Catches: an empty pipe silently clearing the stored secret.
        self.add_x()
        code, _, err = with_stdin("", run_cli, self.root, "squad-config", "account", "edit", "x", "--secret", "-")
        self.assertEqual(code, 1)
        self.assertIn("stdin was empty", err)
        self.assertEqual(run_cli(self.root, "squad-config", "account", "secret", "x")[1], SECRET + "\n")

    def test_stdin_secret_cleaned(self):
        # Catches: a BOM or CRLF from a Windows pipe kept in the secret, or a non-latin-1 one stored.
        with_stdin("\ufeffsk-abc12345\r\n", run_cli_json, self.root, "squad-config", "account", "add", "x",
                   "--kind", "subscription", "--secret", "-")
        self.assertEqual(run_cli(self.root, "squad-config", "account", "secret", "x")[1], SECRET + "\n")
        code, _, err = with_stdin("tok\u2028x", run_cli, self.root, "squad-config", "account", "edit", "x",
                                  "--secret", "-")
        self.assertEqual(code, 1)
        self.assertIn("secret has a character that cannot go in an HTTP header", err)
        code, _, err = with_stdin("\ufeff\n", run_cli, self.root, "squad-config", "account", "edit", "x",
                                  "--secret", "-")
        self.assertEqual(code, 1)
        self.assertIn("stdin was empty", err)
        self.assertEqual(run_cli(self.root, "squad-config", "account", "secret", "x")[1], SECRET + "\n")

    def test_account_models_add_and_fast(self):
        run_cli_json(self.root, "squad-config", "account", "add", "x", "--kind", "api", "--protocol",
                     "anthropic-messages", "--auth-header", "x-api-key")
        out = run_cli_json(self.root, "squad-config", "account", "models", "x", "--add", "a", "--add", "b",
                           "--fast", "a")
        self.assertEqual((out["models"], out["fast_model"]), (["a", "b"], "a"))
        out = run_cli_json(self.root, "squad-config", "account", "models", "x", "--no-fast")
        self.assertIsNone(out["fast_model"])

    def test_account_edit_move_rest_remove(self):
        self.add_x(on=False)
        run_cli_json(self.root, "squad-config", "account", "add", "y", "--kind", "subscription")
        run_cli_json(self.root, "squad-config", "account", "models", "y", "--add", "sonnet", "--add", "opus",
                     "--add", "haiku")
        run_cli_json(self.root, "squad-config", "account", "edit", "y", "--enable")
        for p in ("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low"):
            run_cli_json(self.root, "squad-config", "profile", "edit", p, "--enable")
        run_cli_json(self.root, "squad-config", "account", "move", "y", "1")
        run_cli_json(self.root, "squad-config", "account", "edit", "x", "--disable", "--rename", "z")
        run_cli_json(self.root, "squad-config", "account", "rest", "y", "--until", "2026-12-07T12:00:00Z",
                     "--error", "limit")
        accounts = run_cli_json(self.root, "squad-config", "account", "list")
        self.assertEqual([(a["name"], a["priority"], a["enabled"]) for a in accounts],
                         [("y", 1, True), ("z", 2, False)])
        self.assertEqual(accounts[0]["resting_until"], "2026-12-07T12:00:00.000Z")
        run_cli_json(self.root, "squad-config", "account", "remove", "z")
        self.assertEqual([a["name"] for a in run_cli_json(self.root, "squad-config", "account", "list")], ["y"])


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
        with mock.patch.object(model_catalog_http, "_open", http):
            code, out, _ = run_cli(self.root, "squad-config", "account", "models", "rv", "--fetch")
        self.assertEqual((code, out), (0, "gpt-a\ngpt-b\n"))
        self.assertEqual(http.calls[0][1]["authorization"], f"Bearer {KEY}")
        http = FakeHttp({"data": [{"id": "gpt-a"}]})
        with mock.patch.object(model_catalog_http, "_open", http):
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
