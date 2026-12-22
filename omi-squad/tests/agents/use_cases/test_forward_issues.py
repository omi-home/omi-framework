"""Forward framework-issues.md: each block to the framework board, sent ones set aside, the rest kept."""
import unittest

import helpers  # noqa: F401
from fake_ports import FakeFeedback, FakeFiles, fake_ports
from omi_squad.agents.use_cases.forward_issues import forward_issues
from omi_squad.shared.domain.errors import ConfigError, InfraError, SquadError

REFUSAL = "omi-board: field-feedback: too much project detail; rewrite in framework terms"
FILE = "framework-issues.md"
ONE = "# omi-squad: gate ignores verify paths\n\n## What happened\n\nIt ran nothing.\n"
TWO = "# gap: omi-skills: no step for X\n\n## What happened\n\nNone.\n"


class ForwardIssues(unittest.TestCase):
    def forward(self, text, feedback=None, files=None):
        files = files or FakeFiles()
        if text is not None:
            files.write("OMI-2", FILE, text)
        lines = forward_issues(fake_ports(files=files, feedback=feedback), "OMI-2")
        return lines, files

    def test_no_file_or_empty_file_gives_no_line(self):
        for text in (None, "", "\n\n"):
            with self.subTest(text=text):
                feedback = FakeFeedback()
                self.assertEqual(self.forward(text, feedback)[0], [])
                self.assertEqual(feedback.sent, [])

    def test_the_task_key_in_a_run_path_is_removed_only_where_it_ends(self):
        block = ("# omi-squad: x fails\n\n## What happened\n\nSee /runs/OMI-1/task.md and /runs/OMI-12/x.\n")
        feedback = FakeFeedback([{"key": "OMI-5", "new": True, "occurrences": 1}])
        files = FakeFiles()
        files.write("OMI-1", FILE, block)
        forward_issues(fake_ports(files=files, feedback=feedback), "OMI-1")
        self.assertEqual(feedback.sent[0][2], "\n## What happened\n\nSee /runs/<KEY>/task.md and /runs/OMI-12/x.\n")
        self.assertEqual(files.read("OMI-1", "framework-issues-sent-1.md"), block)

    def test_without_a_workspace_the_file_is_kept(self):
        lines, files = self.forward(ONE)
        self.assertEqual(lines, ["OMI-2 framework issues kept: runs/OMI-2/framework-issues.md"])
        self.assertEqual(files.runs["OMI-2"], {FILE: ONE})

    def test_sent_new_and_plus_one(self):
        feedback = FakeFeedback([{"key": "OMI-170", "new": True, "occurrences": 1},
                                 {"key": "OMI-9", "new": False, "occurrences": 3}])
        lines, files = self.forward(ONE + TWO, feedback)
        self.assertEqual(lines, ["OMI-2 reported to omi-framework: OMI-170 (new)",
                                 "OMI-2 reported to omi-framework: (+1 to OMI-9)"])
        self.assertEqual(feedback.sent, [("bug", "omi-squad: gate ignores verify paths",
                                          "\n## What happened\n\nIt ran nothing.\n"),
                                         ("change", "omi-skills: no step for X", "\n## What happened\n\nNone.\n")])
        self.assertFalse(files.exists("OMI-2", FILE))
        self.assertEqual(files.read("OMI-2", "framework-issues-sent-1.md"), ONE + TWO)

    def test_refused_block_stays_and_sent_one_moves(self):
        feedback = FakeFeedback([{"key": "OMI-170", "new": True, "occurrences": 1}, SquadError(REFUSAL)])
        lines, files = self.forward(ONE + TWO, feedback)
        self.assertEqual(lines, ["OMI-2 reported to omi-framework: OMI-170 (new)",
                                 "OMI-2 framework issue refused (too much project detail): "
                                 "runs/OMI-2/framework-issues.md"])
        self.assertEqual(files.read("OMI-2", FILE), TWO)
        self.assertEqual(files.read("OMI-2", "framework-issues-sent-1.md"), ONE)

    def test_a_second_file_goes_to_the_next_number(self):
        files = FakeFiles()
        files.write("OMI-2", "framework-issues-sent-1.md", "old\n")
        lines, files = self.forward(TWO, FakeFeedback(), files)
        self.assertEqual(files.read("OMI-2", "framework-issues-sent-1.md"), "old\n")
        self.assertEqual(files.read("OMI-2", "framework-issues-sent-2.md"), TWO)

    def test_other_errors_keep_the_block(self):
        # Catches: a missing, broken or busy framework board losing the report.
        for exc in (InfraError("omi-board: database busy"), ConfigError("omi-board not found"),
                    SquadError("omi-board: missing section ## Expected")):
            with self.subTest(exc=exc):
                lines, files = self.forward(ONE, FakeFeedback([exc]))
                self.assertEqual(lines, [f"OMI-2 framework issue not sent ({exc}): runs/OMI-2/framework-issues.md"])
                self.assertEqual(files.runs["OMI-2"], {FILE: ONE})

    def test_an_odd_answer_costs_only_its_block(self):
        # Catches: a framework board of another version (no answer, missing keys, bad JSON) losing the
        # blocks already sent or stopping the ones after it.
        three = ONE + TWO + "# omi-board: third\n\n## What happened\n\nX.\n"
        lines, files = self.forward(three, FakeFeedback([{"key": "OMI-1", "new": True, "occurrences": 1}, None,
                                                         {"key": "OMI-3", "new": False, "occurrences": 2}]))
        self.assertEqual(lines, ["OMI-2 reported to omi-framework: OMI-1 (new)",
                                 "OMI-2 framework issue not sent (unexpected answer from the framework board): "
                                 "runs/OMI-2/framework-issues.md",
                                 "OMI-2 reported to omi-framework: (+1 to OMI-3)"])
        self.assertEqual(files.read("OMI-2", FILE), TWO)
        self.assertEqual(files.read("OMI-2", "framework-issues-sent-1.md"),
                         ONE + "# omi-board: third\n\n## What happened\n\nX.\n")
        for answer, message in (({}, "unexpected answer from the framework board"),
                                (ValueError("Expecting value: line 1 column 1"), "Expecting value: line 1 column 1")):
            with self.subTest(answer=answer):
                lines, files = self.forward(ONE, FakeFeedback([answer]))
                self.assertEqual(lines, [f"OMI-2 framework issue not sent ({message}): runs/OMI-2/framework-issues.md"])
                self.assertEqual(files.runs["OMI-2"], {FILE: ONE})

    def test_text_without_a_title_is_not_sent(self):
        feedback = FakeFeedback()
        lines, files = self.forward("loose words\n" + ONE, feedback)
        self.assertEqual(lines, ["OMI-2 framework issue not sent (no `# <plugin>: <short problem>` title): "
                                 "runs/OMI-2/framework-issues.md",
                                 "OMI-2 reported to omi-framework: OMI-101 (new)"])
        self.assertEqual(len(feedback.sent), 1)
        self.assertEqual(files.read("OMI-2", FILE), "loose words\n")
        self.assertEqual(files.read("OMI-2", "framework-issues-sent-1.md"), ONE)


if __name__ == "__main__":
    unittest.main()
