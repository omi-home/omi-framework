"""FeedbackBoard: one block becomes one `field-feedback add` call on the framework workspace's board."""
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
from omi_squad.agents.adapters.feedback_board import FeedbackBoard

CALL = "omi_squad.shared.adapters.board_client.BoardClient.call"
BOARD_INIT = "omi_squad.shared.adapters.board_client.BoardClient.__init__"


class FeedbackBoardSend(unittest.TestCase):
    def send(self, settings):
        roots = []

        def init(client, root, script=None):
            roots.append(Path(root))
        with mock.patch(BOARD_INIT, init), \
                mock.patch(CALL, return_value={"key": "OMI-1", "new": True, "occurrences": 1}) as call:
            result = FeedbackBoard(settings, "minibox").send("bug", "omi-squad: x fails", "## What happened\n")
        self.assertEqual(result, {"key": "OMI-1", "new": True, "occurrences": 1})
        self.assertEqual(roots, [Path(settings["workspace"])])
        return call.call_args

    def test_argv_with_label_and_redact_words(self):
        args = self.send({"workspace": "/fw", "project_label": True, "redact": ["minibox", "totp"]})
        self.assertEqual(args.args, ("field-feedback", "add", "--kind", "bug", "--title", "omi-squad: x fails",
                                     "--body-file", "-", "--project", "minibox", "--redact", "minibox", "totp"))
        self.assertEqual(args.kwargs, {"stdin": "## What happened\n"})

    def test_no_project_name_without_label_and_no_empty_redact(self):
        # Catches: project_label false still naming the project, or a bare --redact the board refuses.
        args = self.send({"workspace": "/fw", "project_label": False, "redact": []})
        self.assertEqual(args.args, ("field-feedback", "add", "--kind", "bug", "--title", "omi-squad: x fails",
                                     "--body-file", "-"))
        self.assertNotIn("minibox", " ".join(args.args))


if __name__ == "__main__":
    unittest.main()
