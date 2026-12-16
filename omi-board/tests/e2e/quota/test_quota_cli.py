"""The quota commands end to end: `account usage --event -` and `account refresh`."""
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fake_http import MESSAGES_HEADERS, FakeHttp, _http_error, _Response
from helpers import make_root, run_cli, run_cli_json
from omi_board.quota.adapters.claude_subscription_api import USAGE_URL

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "rate_limit_event.jsonl"
EVENT = FIXTURE.read_text(encoding="utf-8").splitlines()[1]


def event(five_status="allowed", five=0.2, seven=0.7):
    data = json.loads(EVENT)
    windows = data["rate_limit_info"]["unifiedWindows"]
    windows["five_hour"].update(status=five_status, utilization=five)
    windows["seven_day"]["utilization"] = seven
    return json.dumps(data)


class QuotaCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        for name in ("A", "B"):
            with mock.patch("sys.stdin", io.StringIO(f"tok-{name}\n")):
                run_cli_json(self.root, "squad-config", "account", "add", name, "--kind", "subscription",
                             "--secret", "-")
            run_cli_json(self.root, "squad-config", "account", "models", name, "--add", "sonnet", "--add", "opus", "--add", "haiku")
            run_cli_json(self.root, "squad-config", "account", "edit", name, "--enable")
        for p in ("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low"):
            run_cli_json(self.root, "squad-config", "profile", "edit", p, "--enable")

    def tearDown(self):
        self._tmp.cleanup()

    def test_usage_from_stdin_and_threshold_pick(self):
        # Catches: pick ignoring recorded usage, so a near-limit subscription keeps getting runs.
        data = json.loads(event(five=0.95))   # the CLI uses the real clock: resets one hour / one day from now
        for window, seconds in (("five_hour", 3600), ("seven_day", 86400)):
            data["rate_limit_info"]["unifiedWindows"][window]["resetsAt"] = int(time.time()) + seconds
        lines = json.dumps(data) + '\n{"type":"result"}\n'
        with mock.patch("sys.stdin", io.StringIO(lines)):
            answer = run_cli_json(self.root, "squad-config", "account", "usage", "A", "--event", "-")
        self.assertEqual(answer, {"limited": False, "resets_at": None})
        self.assertEqual(run_cli_json(self.root, "squad-config", "pick", "engineer")["account"], "B")
        code, _, err = run_cli(self.root, "squad-config", "account", "usage", "A", "--event", "x")
        self.assertEqual(code, 1)
        self.assertIn("--event", err)

    def test_refresh_command(self):
        http = FakeHttp(usage=lambda: _http_error(USAGE_URL, 429, {"Retry-After": "60"}),
                        messages=lambda: _Response(200, MESSAGES_HEADERS))
        with mock.patch("urllib.request.urlopen", http):
            data = run_cli_json(self.root, "squad-config", "account", "refresh", "A")
        self.assertEqual(data["source"], "read")
        self.assertIn("five_hour", data["usage"])

if __name__ == "__main__":
    unittest.main()
