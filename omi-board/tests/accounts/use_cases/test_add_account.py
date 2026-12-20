"""omi_board.accounts.use_cases.add_account: the account rules, its secret sealed and never answered."""
import json
import tempfile
import unittest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.edit_account import edit_account
from omi_board.accounts.use_cases.secret_of import secret_of
from omi_board.entry.wiring import accounts_ports, settings_ports
from omi_board.settings.use_cases.show import show
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

SECRET = "sk-abc12345"


class AddAccount(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, *args, **kwargs):
        with transaction(self.conn):
            return fn(accounts_ports(self.conn), *args, **kwargs)

    def test_secret_never_in_the_answer(self):
        # Catches: the secret in the add result or in show (only the hint may appear).
        added = self.do(add_account, "A", "subscription", "t", secret=SECRET, models=["sonnet"])
        shown = show(settings_ports(self.conn), "2026-12-07T10:00:00Z")
        for text in (json.dumps(added), json.dumps(shown)):
            self.assertNotIn(SECRET, text)
        account = shown["accounts"][0]
        self.assertEqual((account["secret_hint"], account["has_secret"]), ("...2345", True))

    def test_quota_source(self):
        sub = self.do(add_account, "S", "subscription", "t", secret="tok-S-0000")
        self.assertEqual((sub["quota_source"], sub["min_balance"], sub["quota_url"], sub["read_cost"]),
                         ("claude-subscription", None, None, "~8 input tokens per read"))
        api = self.do(add_account, "K", "api", "t", protocol="openai-chat", base_url="https://x.example/v1")
        self.assertEqual((api["quota_source"], api["read_cost"]), (None, None))
        with self.assertRaisesRegex(BoardError, "is for subscription accounts, not api$"):
            self.do(add_account, "K2", "api", "t", protocol="openai-chat", base_url="https://x.example/v1",
                    quota_source="claude-subscription")
        with self.assertRaisesRegex(BoardError, "^min_balance needs a balance quota source$"):
            self.do(add_account, "K3", "api", "t", protocol="openai-chat", base_url="https://x.example/v1",
                    min_balance=1)
        self.assertFalse(self.conn.execute("SELECT 1 FROM accounts WHERE name IN ('K2', 'K3')").fetchall())
        self.assertIn(("S", "quota_source", "claude-subscription"), [tuple(r) for r in self.conn.execute(
            "SELECT name, field, new_value FROM settings_events")])

    def test_subscription_priority_and_models(self):
        first = self.do(add_account, "A", "subscription", "t", secret="tok-A-0000",
                        models=["sonnet", " sonnet", "opus"])
        self.assertEqual((first["priority"], first["models"], first["enabled"]), (1, ["sonnet", "opus"], True))
        self.do(add_account, "B", "subscription", "t", secret="tok-B-0000")
        self.do(add_account, "C", "subscription", "t", secret="tok-C-0000", priority=1)
        self.assertEqual([a["name"] for a in show(settings_ports(self.conn), "2026-12-07T10:00:00Z")["accounts"]],
                         ["C", "A", "B"])
        with self.assertRaisesRegex(BoardError, "^account 'A' already exists$"):
            self.do(add_account, " A ", "subscription", "t", secret="tok-A-0000")
        with self.assertRaisesRegex(BoardError, "^account name cannot be empty$"):
            self.do(add_account, " ", "subscription", "t", secret="tok-A-0000")

    def test_api_account_rules(self):
        with self.assertRaisesRegex(BoardError, "base_url"):
            self.do(add_account, "oa", "api", "t", protocol="openai-chat", secret=SECRET)
        with self.assertRaisesRegex(BoardError, "protocol"):
            self.do(add_account, "np", "api", "t", base_url="https://x", secret=SECRET)
        with self.assertRaisesRegex(BoardError, "auth_header"):
            self.do(add_account, "ah", "api", "t", protocol="openai-chat", auth_header="x-api-key",
                    base_url="https://x")
        with self.assertRaisesRegex(BoardError, "priority"):
            self.do(add_account, "pr", "api", "t", protocol="google", base_url="https://x", priority=1)
        with self.assertRaisesRegex(BoardError, "subscription"):
            self.do(add_account, "sb", "subscription", "t", base_url="https://x")
        anthropic = self.do(add_account, "anth", "api", "t", protocol="anthropic-messages",
                            auth_header="x-api-key", secret=SECRET)
        self.assertEqual((anthropic["base_url"], anthropic["priority"], anthropic["models"]), (None, None, []))
        deepseek = self.do(add_account, "ds", "api", "t", protocol="anthropic-messages",
                           base_url="https://api.deepseek.com/anthropic")
        self.assertEqual(deepseek["auth_header"], "bearer")

    def test_secret_cleaned_and_header_safe(self):
        # Catches: a BOM or CRLF from a Windows pipe stored in the secret, or a secret no HTTP header can carry.
        self.do(add_account, "A", "subscription", "t", secret="\ufefftok\r\n")
        self.assertEqual(self.do(secret_of, "A"), "tok")
        for write in (lambda: add_account(accounts_ports(self.conn), "B", "subscription", "t", secret="tok\u2028x"),
                      lambda: edit_account(accounts_ports(self.conn), "A", "t", secret="tok\u2028x")):
            with self.assertRaisesRegex(BoardError, "^secret has a character that cannot go in an HTTP header$"):
                with transaction(self.conn):
                    write()
        self.assertEqual(self.do(secret_of, "A"), "tok")


if __name__ == "__main__":
    unittest.main()
