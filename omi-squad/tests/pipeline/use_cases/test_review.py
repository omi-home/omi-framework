"""review: the engineer's proof lines in the review request."""
import dataclasses
import unittest
from pathlib import Path
from types import SimpleNamespace

from fake_ports import FakeBoard, FakeFiles, FakeState, pipeline_fake_ports
from fake_squad import ReviewAgents
from omi_squad.pipeline.use_cases.review import review

HEADER = ("Engineer's proof that tests fail without the code (do not rerun it; a new check, limit, permission or "
          "error branch without proof is a `risk`):\n")
ASK = "\nWrite /runs/OMI-2/review.md"
CONSTRAINT_RULE = ("The packet's Project Constraints and Global Constraints bind this diff: a break of one is a `risk`; "
                  "where the two contradict each other, write a `q` that quotes both lines.")
PROOF = ("a.go:3 limit removed -> TestLimit failed", "a.go:9 refusal removed -> TestRefused failed")


class FakeGit:
    def __init__(self, merge_base="g1"):
        self.merge_base = merge_base
        self.calls = []

    def run(self, repo, *args, check=True):
        self.calls.append((str(repo), args, check))
        return self.merge_base if args[0] == "merge-base" else ""


class ProofInRequest(unittest.TestCase):
    def _requests(self, report, state=None, files=(), constraints=None, review_text="No findings.",
                  expected_stop=None, merge_base="g1", previous_review=None):
        """The run folder after a review of OMI-2 whose engineer wrote `report` (None: no report.md)."""
        initial = {} if report is None else {"report.md": report}
        if previous_review is not None:
            initial["review.md"] = previous_review
        runs = FakeFiles(runs={"OMI-2": initial})
        item = {"key": "OMI-2", "repo": "sandbox/api", "title": "Orders list", "risk": "medium", "stage": "gate",
                "files": [{"path": p} for p in files], "parent": None}
        git = FakeGit(merge_base)
        p = dataclasses.replace(pipeline_fake_ports(
            board=FakeBoard(item=item), state=FakeState({"OMI-2": {"gated_sha": "g2", **(state or {})}}),
            runs=runs, agents=ReviewAgents(runs, review_text)), git=git)
        self.git = git
        stop = review(p, SimpleNamespace(root=Path("/w"), base_branch="develop", constraints=constraints), "OMI-2")
        self.stop = stop
        if expected_stop is None:
            self.assertIsNone(stop)
        else:
            self.assertEqual((stop.key, stop.kind), expected_stop)
        return runs

    def test_request_lists_the_proof_lines(self):
        # Catches: the reviewer not shown what the engineer proved.
        runs = self._requests("Status: DONE\nRulings: none\n" + "".join(f"Proof: {line}\n" for line in PROOF))
        self.assertIn(f"{HEADER}- {PROOF[0]}\n- {PROOF[1]}\n{ASK}", runs.read("OMI-2", "review-request.md"))

    def test_request_says_when_no_proof_was_given(self):
        # Catches: missing proof left out silently, so the reviewer never reports it.
        for name, report in {"no proof": "Status: DONE\nRulings: none\n", "no report": None}.items():
            with self.subTest(name):
                self.assertIn(f"{HEADER}- none given\n{ASK}",
                              self._requests(report).read("OMI-2", "review-request.md"))

    def test_request_without_lint_groups_goes_straight_to_the_proof(self):
        # Catches: a state from before `lint_groups`, or one with nothing in it, leaving an empty block in the request.
        for state in ({}, {"lint_groups": {"clean": [], "off": []}}):
            with self.subTest(state=state):
                request = self._requests("Status: DONE\n", state).read("OMI-2", "review-request.md")
                self.assertIn(f"do not re-run them): none\n\n{HEADER}", request)

    def test_request_lists_the_removed_comments(self):
        # Catches: the reviewer not told which comments the engineer removed with a Ruling line.
        removed = "a.go: [lost-comments] loses 1 comment or docstring lines (-1 +0) → fix it"
        request = self._requests("Status: DONE\n", {"ruled_comments": [removed]}).read("OMI-2", "review-request.md")
        self.assertIn("Comments the engineer removed with a reason (a comment that was still true is a `risk`):\n"
                      f"- {removed}\n\n{HEADER}", request)
        self.assertNotIn("Comments the engineer removed", self._requests("Status: DONE\n").read("OMI-2",
                                                                                                "review-request.md"))

    def test_re_review_has_it_in_both_requests(self):
        # Catches: a fresh reviewer of a re-review (session gone) not seeing the proof.
        runs = self._requests(f"Status: DONE\nRulings: none\nProof: {PROOF[0]}\n",
                              {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode", "reviewed_sha": "g1"})
        for name in ("review-request.md", "review-request-full.md"):
            with self.subTest(name):
                self.assertIn(f"{HEADER}- {PROOF[0]}\n{ASK}", runs.read("OMI-2", name))

    def test_request_names_project_constraints_on_re_review(self):
        runs = self._requests(f"Status: DONE\nRulings: none\nProof: {PROOF[0]}\n",
                              {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode", "reviewed_sha": "g1"},
                              constraints="docs/constraints.md")
        for name in ("review-request.md", "review-request-full.md"):
            with self.subTest(name):
                request = runs.read("OMI-2", name)
                self.assertIn(CONSTRAINT_RULE, request)
                self.assertIn("Task packet: /runs/OMI-2/task.md\n" + CONSTRAINT_RULE, request)

    def test_request_does_not_name_project_constraints_without_key(self):
        state = {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode", "reviewed_sha": "g1"}
        runs = self._requests("Status: DONE\nRulings: none\n", state)
        for name in ("review-request.md", "review-request-full.md"):
            with self.subTest(name):
                self.assertNotIn("Project Constraints", runs.read("OMI-2", name))

    def test_q_finding_stops_review_even_outside_files(self):
        runs = self._requests("docs/plans/p.md:L1: q: project rule conflicts with plan outside Files: x.md\n",
                              review_text="docs/plans/p.md:L1: q: project rule conflicts with plan outside Files: x.md\n",
                              expected_stop=("OMI-2", "findings"))
        self.assertEqual(runs.read("OMI-2", "review.md"),
                         "docs/plans/p.md:L1: q: project rule conflicts with plan outside Files: x.md\n")

    def test_risk_outside_files_still_passes(self):
        runs = self._requests("docs/plans/p.md:L1: risk: project issue outside Files: x.md\n",
                              review_text="docs/plans/p.md:L1: risk: project issue outside Files: x.md\n")
        self.assertEqual(runs.read("OMI-2", "review.md"),
                         "docs/plans/p.md:L1: risk: project issue outside Files: x.md\n")

    def test_q_finding_stops_review(self):
        runs = self._requests("docs/plans/p.md:L1: q: project rule conflicts with plan\n", review_text="docs/plans/p.md:L1: q: project rule conflicts with plan\n", expected_stop=("OMI-2", "findings"))
        self.assertEqual(runs.read("OMI-2", "review.md"), "docs/plans/p.md:L1: q: project rule conflicts with plan\n")

    def test_re_review_diff_is_limited_to_the_task_files(self):
        # Catches: a re-review after a rebase diffing other tasks' commits (pulled in since the
        # reviewed commit) as this task's changes; a file with a space must stay one pathspec.
        runs = self._requests(f"Status: DONE\nRulings: none\nProof: {PROOF[0]}\n",
                              {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode", "reviewed_sha": "g1"},
                              files=("a.go", "my file.go"))
        self.assertIn("git diff g1..HEAD -- a.go 'my file.go'", runs.read("OMI-2", "review-request.md"))
        self.assertIn(" (changes since your last review in this task's Files; when that commit is unknown here, "
                      "read the whole diff: `git diff origin/develop...HEAD`)", runs.read("OMI-2", "review-request.md"))
        self.assertIn("git diff origin/develop...HEAD", runs.read("OMI-2", "review-request-full.md"))

    def test_re_review_without_files_has_no_pathspec(self):
        # Catches: a bare ` -- ` with no pathspec after it breaking the re-review diff command.
        runs = self._requests(f"Status: DONE\nRulings: none\nProof: {PROOF[0]}\n",
                              {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode", "reviewed_sha": "g1"})
        request = runs.read("OMI-2", "review-request.md")
        self.assertIn("Diff to review: `git diff g1..HEAD`", request)
        self.assertNotIn("git diff g1..HEAD -- ", request)

    def test_re_review_asks_merge_base_on_the_hub(self):
        # Catches: assuming the reviewed commit is still on the branch without checking the hub.
        self._requests("Status: DONE\n", {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode",
                                          "reviewed_sha": "g1"})
        self.assertEqual(self.git.calls, [("/w/.omi/squad/hub/sandbox--api.git", ("merge-base", "g1", "g2"), False)])

    def test_re_review_at_reviewed_sha_keeps_the_since_diff(self):
        # Catches: telling the reviewer to re-read the whole branch when nothing was rebased.
        runs = self._requests("Status: DONE\n", {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode",
                                                "reviewed_sha": "g1"}, files=("a.go",), merge_base="g1")
        self.assertIn("Diff to review: `git diff g1..HEAD -- a.go` (changes since your last review in this task's "
                      "Files; when that commit is unknown here, read the whole diff: "
                      "`git diff origin/develop...HEAD`)", runs.read("OMI-2", "review-request.md"))

    def test_re_review_after_a_rebase_uses_range_diff(self):
        # Catches: `git diff <reviewed_sha>..HEAD` after a rebase, which shows the reviewer rewritten commits
        # they already read as changes (OMI-658).
        runs = self._requests("Status: DONE\n", {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode",
                                                "reviewed_sha": "g1"}, files=("a.go",), merge_base="g0")
        expected = ("Diff to review: `git range-diff origin/develop g1 HEAD` (the branch was rebased since your "
                    "last review: commits marked `=` you have read; read each one marked `!` or `>` with "
                    "`git show <sha>`; when the old commit is unknown here, read the whole diff: "
                    "`git diff origin/develop...HEAD`)")
        self.assertIn(expected, runs.read("OMI-2", "review-request.md"))
        self.assertNotIn("git diff g1..HEAD", runs.read("OMI-2", "review-request.md"))
        self.assertIn("Diff to review: `git diff origin/develop...HEAD`",
                      runs.read("OMI-2", "review-request-full.md"))

    def test_re_review_with_an_unknown_commit_uses_range_diff(self):
        # Catches: a `merge-base` that returned empty (the old commit is gone) still getting `git diff g1..HEAD`.
        runs = self._requests("Status: DONE\n", {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode",
                                                "reviewed_sha": "g1"}, merge_base="")
        self.assertIn("Diff to review: `git range-diff origin/develop g1 HEAD` (the branch was rebased since your "
                      "last review:", runs.read("OMI-2", "review-request.md"))

    def test_findings_stop_names_files_of_a_repeated_risk(self):
        # Catches: a second review's stop not naming the files where a risk or bug repeats.
        state = {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode", "reviewed_sha": "g1"}
        cases = [
            ("a risk in a.py in both reviews",
             "a.py:L1: risk: old\n", "a.py:L2: risk: new\n",
             "runs/OMI-2/review.md; risks again in a.py: ask first whether the mechanism can go"),
            ("a bug in a.py and b.py in both",
             "a.py:L1: bug: old\nb.py:L1: bug: old\n",
             "b.py:L2: bug: new\na.py:L2: bug: new\n",
             "runs/OMI-2/review.md; risks again in a.py, b.py: ask first whether the mechanism can go"),
            ("a risk in a.py, then one in b.py",
             "a.py:L1: risk: old\n", "b.py:L2: risk: new\n", "runs/OMI-2/review.md"),
            ("a nit in a.py, then a risk in a.py",
             "a.py:L1: nit: old\n", "a.py:L2: risk: new\n", "runs/OMI-2/review.md"),
            ("a first review",
             None, "a.py:L2: risk: new\n", "runs/OMI-2/review.md"),
        ]
        for name, previous, review_text, detail in cases:
            with self.subTest(name):
                self._requests("Status: DONE\n", state if previous else None,
                               review_text=review_text, previous_review=previous,
                               expected_stop=("OMI-2", "findings"))
                self.assertEqual(self.stop.detail, detail)

    def test_request_asks_for_fixed_or_open_lines_in_previous_findings(self):
        # Catches: a re-review restating closed findings in a form the parser reads as new findings (OMI-660).
        runs = self._requests("Status: DONE\n", {"reviewer_session": "r-1", "reviewer_session_harness": "claudecode",
                                                "reviewed_sha": "g1"})
        self.assertIn("in the form `- fixed: <finding line>` or `- open: <finding line>`",
                      runs.read("OMI-2", "review-request.md"))


if __name__ == "__main__":
    unittest.main()
