"""task_file: `lint.json` parsed into a LintTask, or a ConfigError naming what is wrong."""
import json
import unittest

import helpers  # noqa: F401
from omi_lint.change.domain.task_file import LintTask, parse_task
from omi_lint.shared.domain.config import ConfigError

FULL = {"repo": "omi-framework", "base": "develop", "files": ["p/a.py", "p/web/"], "auto_files": ["p/tests/"],
        "allow": ["tests", "comments"], "excused": ["p/a.py"],
        "test_commands": [{"app": "p", "command": "python3 -m pytest tests"}], "report": "report.md"}


class ParseTask(unittest.TestCase):
    def assert_error(self, text, key):
        with self.assertRaises(ConfigError) as caught:
            parse_task(text)
        self.assertIn(key, str(caught.exception))

    def test_full_file(self):
        self.assertEqual(parse_task(json.dumps(FULL)), LintTask(
            repo="omi-framework", base="develop", files=("p/a.py", "p/web/"), auto_files=("p/tests/",),
            allow=frozenset({"tests", "comments"}), excused=frozenset({"p/a.py"}),
            test_commands=(("p", "python3 -m pytest tests"),), report="report.md"))

    def test_invalid_json(self):
        self.assert_error("{", "lint.json")

    def test_not_an_object(self):
        self.assert_error("[]", "must be an object")

    def test_missing_files(self):
        self.assert_error(json.dumps({k: v for k, v in FULL.items() if k != "files"}), "'files'")

    def test_files_as_text(self):
        self.assert_error(json.dumps({**FULL, "files": "p/a.py"}), "'files'")

    def test_unknown_allow(self):
        self.assert_error(json.dumps({**FULL, "allow": ["scope"]}), "'allow'")

    def test_allow_proof(self):
        # Catches: `allow: proof` refused though it turns the proof rule off.
        self.assertEqual(parse_task(json.dumps({**FULL, "allow": ["proof"]})).allow,
                         frozenset({"proof"}))

    def test_number_as_repo(self):
        self.assert_error(json.dumps({**FULL, "repo": 1}), "'repo'")

    def test_number_in_excused(self):
        self.assert_error(json.dumps({**FULL, "excused": [1]}), "'excused'")

    def test_test_command_without_command(self):
        self.assert_error(json.dumps({**FULL, "test_commands": [{"app": "p"}]}), "'test_commands'")

    def test_test_commands_not_a_list(self):
        self.assert_error(json.dumps({**FULL, "test_commands": {}}), "'test_commands'")
