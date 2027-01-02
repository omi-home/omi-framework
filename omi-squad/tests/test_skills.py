"""The `squad` skill and role templates: frontmatter, short bodies, and every command named exists."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import PLUGIN
from omi_squad.entry.cli import main

SKILL = PLUGIN / "skills" / "squad" / "SKILL.md"


def _split(text):
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise AssertionError("SKILL.md has no frontmatter block")
    return m.group(1), m.group(2)


def _commands():
    parser = main.build_parser()
    return {name for action in parser._subparsers._group_actions for name in action.choices}


class Skill(unittest.TestCase):
    def test_skill_frontmatter_and_commands(self):
        # Catches: the skill teaching a command the CLI does not have, or a bloated body.
        front, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertRegex(front, r"(?m)^name: squad$")
        self.assertIn("Use when", front); self.assertIn("Not for:", front); self.assertIn("Từ khoá:", front)
        self.assertLessEqual(len(body.strip().splitlines()), 95)
        known = _commands()
        for needed in ("init", "next", "run", "fix", "status", "release", "review-plan", "quality-control"):
            self.assertIn(needed, known)
            self.assertIn(f"<omi-squad> {needed}", body)
        for used in re.findall(r"<omi-squad> ([a-z-]+)", body):
            self.assertIn(used, known)

    def test_skill_documents_draft_review(self):
        # Catches: main not told to review a plan draft before asking the user to approve it.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("review-draft", body)

    def test_skill_documents_plan_review_after_a_bug(self):
        # Catches: main not told a bug clears the plan review and that skipping the second review only warns.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        end = body.split("## End of plan")[1].split("\n## ")[0]
        for text in ("bug", "clears its plan review", "second `review-plan`", "main decides",
                     "plan review to come", "quality control warns", "neither blocks the release"):
            self.assertIn(text, end)

    def test_skill_documents_project_constraint_decision(self):
        # Catches: main sending an engineer to settle a contradiction instead of correcting the plan or project file.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if "needs_decision" in line)
        self.assertIn("gate OMI-n", row)
        self.assertIn("project constraints", row)
        self.assertIn("doc approve", row)
        self.assertIn("import-plan", row)
        self.assertIn("fix OMI-n <file>", row)
        findings = next(line for line in body.splitlines() if "OMI-n findings" in line)
        self.assertIn("project constraint", findings)
        self.assertIn("user", findings)
        end = body.split("## End of plan")[1].split("\n## ")[0]
        self.assertIn("project constraint", end)
        self.assertIn("user", end)

    def test_templates_start_constraints_bullet_with_the_condition(self):
        # Catches: a template asserting a section exists when the workspace has no `constraints` key.
        for role in ("engineer", "reviewer"):
            with self.subTest(role):
                text = (PLUGIN / "templates" / role / "AGENTS.md").read_text(encoding="utf-8")
                bullet = next(line for line in text.splitlines()
                              if "Project Constraints" in line)
                self.assertTrue(bullet.startswith("- When the packet has a `## Project Constraints` section,"),
                                bullet[:80])

    def test_the_skill_says_how_to_split(self):
        # Catches: main running a split group, or handing over work whose Files miss earlier changes.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        section = body.split("## Sending work back")[1].split("\n## ")[0]
        paragraph = next(p for p in section.split("\n\n") if "split OMI-n" in p)
        flat = " ".join(paragraph.split())
        for term in ("wait for its stop line", "doc approve", "import-plan", "init",
                     "add task --parent", "move <sub-task> --stage ready", "split OMI-n",
                     "the `fix` command it prints", "every file changed so far", "pass its gate alone"):
            self.assertIn(term, flat)
        row = next(line for line in body.splitlines() if "max_attempts" in line)
        self.assertIn("### Task 5.1", row)
        self.assertIn("split OMI-n", row)
        main = (PLUGIN / "templates" / "main" / "AGENTS.md").read_text(encoding="utf-8")
        row = next(line for line in main.splitlines() if "max_attempts" in line)
        self.assertIn("### Task 5.1", row)
        self.assertIn("split OMI-n", row)

    def test_skill_documents_retry(self):
        # Catches: main not told a task stopped at max_attempts can be retried when the cause was outside it.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if "max_attempts" in line)
        self.assertIn("develop red", row)
        self.assertIn("fix OMI-n <file> --retry", row)

    def test_skill_documents_stalled(self):
        # Catches: main not told a hung run stops parked (or which role stalled), or the engineer template
        # letting tests run in the background.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if "stalled" in line)
        self.assertIn("OMI-n stalled", row)
        self.assertIn("/runs/OMI-n", row)
        self.assertIn("engineer stalled: `fix OMI-n <file>`", row)
        self.assertIn("reviewer stalled: `gate OMI-n`", row)
        self.assertIn("fix OMI-n <file> --profile", row)
        engineer = (PLUGIN / "templates" / "engineer" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("foreground", engineer)
        self.assertIn("test ids", engineer)
        self.assertIn("once at the end", engineer)
        self.assertIn("for pytest only", engineer)
        self.assertIn("`go test ./<package>/...`", engineer)
        self.assertIn("project's test command with the file paths", engineer)
        self.assertIn("timeout", engineer)
        self.assertIn("background", engineer)
        self.assertIn("Ruling: skip F-n already fixed", engineer)

    def test_engineer_template_sends_to_the_packets_lint_command(self):
        # Catches: an engineer asking main for a test or doc the squad adds itself, leaving a file outside Files
        # unexplained, or handing in without the check the gate runs.
        engineer = (PLUGIN / "templates" / "engineer" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("A test, doc or README of a plugin that already has a path in Files may be edited when the "
                      "task's change requires it: the squad adds it to Files by itself, so it needs a `Ruling:` "
                      "line and no question.", engineer)
        self.assertIn("write a `Ruling:` line naming its path and the reason", engineer)
        self.assertIn("run the omi-lint command at the end of the packet's `## Files` section", engineer)
        self.assertIn("until it exits 0", engineer)
        self.assertIn("Never edit", engineer)
        self.assertNotIn("omi-check.py", engineer)

    def test_skill_documents_run_wave_plan(self):
        # Catches: main starting a plan with hand-listed keys (picking up another plan's ready
        # task) instead of `run --wave --plan docs/plans/<plan>.md`.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("run --wave --plan docs/plans/<plan>.md", body)

    def test_skill_documents_nit_only_review_merges(self):
        # Catches: main not told that only bug/risk/q stop at findings, and nit-only reviews merge
        # with their lines recorded as board findings F-n.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if "OMI-n findings" in line)
        self.assertIn("bug", row)
        self.assertIn("risk", row)
        self.assertIn("nit-only", row)
        self.assertIn("board findings", row)
        self.assertIn("F-n", row)

    def test_skill_documents_comment_refusal(self):
        # Catches: main not told a comment-loss refusal goes to the engineer like a test-loss one.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("A gate refusal about lost comments, docstrings or `shortcut:` markers goes to the engineer",
                      body)

    def test_skill_documents_accepting_remaining_findings(self):
        # Catches: main paying another fix round only to get an accepted finding merged.
        section = SKILL.read_text(encoding="utf-8").split("## Sending work back")[1].split("\n## ")[0]
        self.assertIn("without another round", section)
        self.assertIn("`omi_board.py queue add OMI-n`", section)
        self.assertIn("`<omi-squad> merge`", section)

    def test_skill_documents_outside_files_merged(self):
        # Catches: main not told a merged detail naming outside-Files findings needs a task per finding.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if "OMI-n merged" in line)
        self.assertIn("outside-Files findings", row)
        self.assertIn("plan a task for each", row)
        self.assertIn("Files must list the path", row)
        self.assertIn("finding plan F-n --item OMI-m", row)

    def test_skill_documents_init_after_import_plan_on_a_started_plan(self):
        # Catches: main not told that new tasks of a started plan are not ready until `init` checks them.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertRegex(body, r"import-plan[^\n]*\n?[^\n]*init")
        row = next(line for line in body.splitlines() if "OMI-n refused" in line)
        self.assertIn("doc approve", row)
        self.assertIn("import-plan", row)
        self.assertIn("run OMI-n", row)

    def test_skill_documents_locked(self):
        # Catches: main not told a lock conflict waits for the holder's merge, then `gate OMI-n`.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if "OMI-n locked:" in line)
        self.assertIn("wait for OMI-m", row)
        self.assertIn("run the command the stop names", row)

    def test_skill_documents_off_hours_quota(self):
        # Catches: main not told to wait for a profile's off hours or run the command the stop names.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        lines = body.splitlines()
        row = next(line for line in lines if "off hours until" in line)
        resting = next(i for i, line in enumerate(lines) if "resting until <ts>" in line)
        self.assertEqual(lines.index(row), resting + 1)
        self.assertIn("wait for that time and `run` again", row)
        self.assertIn("run the command it names", row)
        self.assertIn("Settings, profile", row)

    def test_skill_documents_scope(self):
        # Catches: main not told a change outside Files stops for a decision (extend Files, or undo), or the
        # reviewer never naming the file its suggested fix needs outside Files.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if "OMI-n scope" in line)
        self.assertIn("add the path to the task's Files", row)
        self.assertIn("doc approve", row)
        self.assertIn("import-plan", row)
        self.assertIn("--repo <repo>", row)
        self.assertIn("gate OMI-n", row)
        self.assertIn("undo", row)
        self.assertIn("a gate failure goes back to the engineer by itself", row)
        reviewer = (PLUGIN / "templates" / "reviewer" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("outside Files:", reviewer)

    def test_skill_documents_interrupted_merge(self):
        # Catches: main not told `merge` also takes back a merge interrupted mid-way.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("interrupted merge", body)
        self.assertIn("<omi-squad> merge", body)

    def test_skill_documents_quality_control(self):
        # Catches: main not told that a failed criterion becomes a bug to run and re-check, a cannot_check
        # needs the user's acceptance, and release refuses without an accepted report.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("## Quality control", body)
        for row in ("quality-control <repo> passed", "quality-control <repo> failed", "quality-control <repo> cannot_check"):
            self.assertIn(row, body)
        self.assertIn("<omi-squad> release <repo>", body)
        for text in ("bug", "quality-control accept", "--reason", "Not verified"):
            self.assertIn(text, body)

    def test_quality_control_docker_covered(self):
        # Catches: main not told what the notes after `passed` ask of it, or the setting offered without its risk.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if line.startswith("| `quality-control <repo> passed`"))
        for text in ("`not on real Docker: <ids>`", "`### Not verified`"):
            self.assertIn(text, row)
        rows = [line for line in body.splitlines() if "`Docker changed during the run: ...`" in line]
        self.assertEqual(len(rows), 1)
        for text in ("| any `quality-control` stop", "tell the user", "remove nothing yourself"):
            self.assertIn(text, rows[0])
        section = body.partition("\n## Quality control\n")[2].partition("\n## ")[0]
        self.assertIn("squad-config set quality_control_docker on", section)
        self.assertIn("host", section)

    def test_skill_documents_stalled_quality_control(self):
        # Catches: main not told that a stalled quality control kept rows and that rerunning asks only for the rest.
        lines = _split(SKILL.read_text(encoding="utf-8"))[1].splitlines()
        cannot = next(i for i, line in enumerate(lines) if line.startswith("| `quality-control <repo> cannot_check:"))
        stalled = [i for i, line in enumerate(lines)
                   if line.startswith("| `quality-control <repo> stalled: ... <n> of <m> criteria kept`")]
        self.assertEqual(len(stalled), 1)
        self.assertGreater(stalled[0], cannot)
        self.assertIn("run `<omi-squad> quality-control <repo>` again: it asks only for the rest", lines[stalled[0]])

    def test_quality_control_template_names_context(self):
        # Catches: the QC agent not told where the cited plans and the board snapshot are.
        text = (PLUGIN / "templates" / "quality-control-engineer" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("/runs/<key>/context/", text)
        self.assertIn("omi_board.py --root /runs/<key>/context/board", text)

    def test_quality_control_template_covers_docker(self):
        # Catches: the QC agent with the host's Docker not told its limits, or without it not told to mark a stand-in.
        text = (PLUGIN / "templates" / "quality-control-engineer" / "AGENTS.md").read_text(encoding="utf-8")
        section = text.partition("\n## Docker\n")[2].partition("\n## ")[0]
        for word in ("$OMI_QC_SCRATCH", "docker run --rm", "prune", "privileged", "`not on real Docker:`"):
            self.assertIn(word, section)

    def test_quality_control_template_covers_throwaway_without_docker(self):
        text = (PLUGIN / "templates" / "quality-control-engineer" / "AGENTS.md").read_text(encoding="utf-8")
        section = text.partition("\n## Docker\n")[2].partition("\n## ")[0]
        for words in ("A throwaway workspace keeps quality_control_docker off",
                      "a quality control inside this one gets no Docker",
                      "Check a criterion about that setting with a stand-in for docker",
                      '"not on real Docker:"'):
            self.assertIn(words, section)

    def test_skill_sends_repeated_risks_to_review_feedback(self):
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if "OMI-n findings" in line)
        self.assertIn("risks again in <file>", row)
        self.assertIn('"Two rounds in a row"', row)
        self.assertIn("review-feedback", row)
        self.assertIn("before writing the fix file", row)

    def test_quality_control_template_writes_rows_as_it_goes(self):
        # Catches: the QC agent writing its report only at the end, so a run cut off by its time limit keeps nothing,
        # or a time limit in the text that is not the one the squad applies.
        from omi_squad.agents.use_cases.agent_run import RUN_SECONDS
        text = " ".join((PLUGIN / "templates" / "quality-control-engineer" / "AGENTS.md").read_text(
            encoding="utf-8").split())
        self.assertIn("first the develop sha (`develop: <the full output of git rev-parse HEAD>`) and the table header", text)
        self.assertIn("then each row as soon as it has its result", text)
        self.assertIn(f"time limit of {RUN_SECONDS['quality-control-engineer'] // 60} minutes", text)

    def test_quality_control_template_reaches_a_port_on_the_host(self):
        # Catches: the QC agent unable to reach a port published on the host's 127.0.0.1, or told it may connect
        # other containers to a network.
        text = (PLUGIN / "templates" / "quality-control-engineer" / "AGENTS.md").read_text(encoding="utf-8")
        section = " ".join(text.partition("\n## Docker\n")[2].partition("\n## ")[0].split())
        for words in ("`127.0.0.1`", '`docker network connect <network> "$(hostname)"`',
                      "use the service name and the container port", "allowed for your own container only"):
            self.assertIn(words, section)

    def test_reviewer_runs_architecture_check(self):
        # Catches: the reviewer role template no longer running the review skill's Architecture check.
        reviewer = (PLUGIN / "templates" / "reviewer" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Architecture check", reviewer)
        self.assertIn("<file>:L<a>[-<b>]: <bug|risk|nit|q>:", reviewer)
        self.assertIn("Verdict:", reviewer)
        self.assertIsNone(re.search("[\U0001F534\U0001F7E1\U0001F535\u2753]", reviewer))
        self.assertIn("risk", reviewer)

    def test_framework_issues_reported_through_the_run_folder(self):
        # Catches: a role not told where framework issues go, or main not told to relay or refile them.
        for role in ("engineer", "reviewer", "quality-control-engineer"):
            with self.subTest(role):
                text = (PLUGIN / "templates" / role / "AGENTS.md").read_text(encoding="utf-8")
                self.assertIn("framework-issues.md", text)
                self.assertIn("# gap: <plugin>: <short problem>", text)
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("reported to omi-framework", body)
        self.assertIn("framework issue refused", body)
        self.assertIn("framework-feedback", body)
        row = next(line for line in body.splitlines() if "framework issue refused" in line)
        self.assertIn("delete that block from `runs/OMI-n/framework-issues.md`", row)

    def test_templates_ask_for_proof(self):
        # Catches: an engineer never asked for proof, or a reviewer not told what to do with it.
        for name in ("report.md", "engineer/AGENTS.md", "reviewer/AGENTS.md"):
            with self.subTest(name):
                self.assertIn("`Proof:", (PLUGIN / "templates" / name).read_text(encoding="utf-8"))

    def test_proof_may_name_several_lines_or_an_untouched_file(self):
        # Catches: the engineer or reviewer told a proof names one line of a changed file, which omi-lint no
        # longer requires.
        report = (PLUGIN / "templates" / "report.md").read_text(encoding="utf-8")
        self.assertIn("Proof: <file>:<line>[,<line>] <what was removed or changed> -> <test id> failed\n", report)
        self.assertIn("Paths are relative to the repo root. In a task that adds only tests, name the production "
                      "file you broke and restored.", report)
        reviewer = (PLUGIN / "templates" / "reviewer" / "AGENTS.md").read_text(encoding="utf-8")
        bullet = next(line for line in reviewer.splitlines() if "`Proof:`" in line)
        self.assertIn("A proof may name several lines (`a.go:3,7-9`), or a file the diff does not touch when the "
                      "task adds only tests.", bullet)

    def test_reviewer_asks_proof_only_of_requests_that_list_it(self):
        # Catches: a plan review, whose request has no proof section, raising a risk for the missing proof.
        text = (PLUGIN / "templates" / "reviewer" / "AGENTS.md").read_text(encoding="utf-8")
        bullet = next(line for line in text.splitlines() if "`Proof:`" in line)
        self.assertIn("When the request lists the engineer's `Proof:` lines", bullet)
        self.assertIn("A plan review's request has no proof section: there a missing proof is no finding", bullet)

    def test_docker_change_of_own_resources_after_a_merge(self):
        # Catches: main bothering the user with the group a merged task removed by itself.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        row = next(line for line in body.splitlines() if "`Docker changed during the run: ...`" in line)
        self.assertIn("(this workspace's own)` needs no report when a task merged during the run", row)

    def test_reviewer_template_project_constraints(self):
        reviewer = (PLUGIN / "templates" / "reviewer" / "AGENTS.md").read_text(encoding="utf-8")
        bullet = next(line for line in reviewer.splitlines()
                      if "Project Constraints" in line and "Global Constraints" in line)
        self.assertIn("risk", bullet)
        self.assertIn("`q`", bullet)

    def test_engineer_template_project_constraints(self):
        # Catches: an engineer settling a contradiction with the project constraints on its own.
        engineer = (PLUGIN / "templates" / "engineer" / "AGENTS.md").read_text(encoding="utf-8")
        bullet = next(line for line in engineer.splitlines()
                      if "Project Constraints" in line and "NEEDS_DECISION" in line)
        self.assertIn("Global Constraints", bullet)

    def test_engineer_template_runs_omi_lint_after_the_report(self):
        # Catches: the role telling the engineer to run omi-lint before the report exists, when its Ruling and
        # Proof lines are what omi-lint judges, or not knowing the comment ruling (OMI-701).
        engineer = (PLUGIN / "templates" / "engineer" / "AGENTS.md").read_text(encoding="utf-8")
        bullet = next(line for line in engineer.splitlines() if "omi-lint command" in line)
        self.assertTrue(bullet.startswith("- Commit, write the report, then run the omi-lint command"), bullet[:80])
        self.assertIn("Only an `uncollected-test` line may stay", bullet)
        self.assertIn("`Ruling: <path> <reason>`", bullet)
        self.assertIn("`Ruling: comment <path> <reason>`", bullet)
        self.assertNotIn("Before you write the report, commit and run", engineer)
        lines = engineer.splitlines()
        self.assertLess(lines.index(next(line for line in lines if "`Proof:` line" in line)), lines.index(bullet))

    def test_engineer_template_layout_wins_over_feature_folders(self):
        # Catches: the engineer following the backend skill's feature folders over the packet's Layout.
        engineer = (PLUGIN / "templates" / "engineer" / "AGENTS.md").read_text(encoding="utf-8")
        bullet = next(line for line in engineer.splitlines() if "Layout" in line)
        self.assertTrue(bullet.startswith("- When the packet has a `## Layout` section,"), bullet[:80])
        self.assertIn("feature folders", bullet)
        self.assertIn("`backend` skill", bullet)

    def test_reviewer_template_judges_by_the_layout_table(self):
        # Catches: the reviewer holding an app with declared layers to the feature folders.
        reviewer = (PLUGIN / "templates" / "reviewer" / "AGENTS.md").read_text(encoding="utf-8")
        bullet = next(line for line in reviewer.splitlines() if "Layout" in line)
        self.assertTrue(bullet.startswith("- When the packet has a `## Layout` section,"), bullet[:80])
        self.assertIn("by that table", bullet)

    def test_reviewer_template_says_fix_round_commits_are_normal(self):
        # Catches: the reviewer raising a finding or q for the extra commits a fix round adds.
        reviewer = (PLUGIN / "templates" / "reviewer" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Commits that a fix round added are normal: never a finding or a `q`, also when the "
                      "plan asks for one commit per task.", reviewer)

    def test_a_hung_test_is_stopped_by_name(self):
        # Catches: a hung test killing the whole run without naming which one (OP: OMI-561 lost ~28 min).
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "test_hung_probe.py"
            probe.write_text(
                "import time\n\n\ndef test_hangs_forever():\n    while True:\n        time.sleep(0.05)\n\n\n"
                "def test_passes_quickly():\n    assert True\n",
                encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "pytest", "-c", str(PLUGIN / "pytest.ini"), "-n", "2",
                 "-p", "no:cacheprovider", "-o", "faulthandler_timeout=2",
                 str(probe)],
                capture_output=True, text=True, timeout=60, cwd=tmp)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output[-3000:])
        self.assertIn("FAILED", output)
        self.assertIn("test_hangs_forever", output)
        self.assertIn("1 passed", output)

    def test_every_plugin_limits_a_test(self):
        # Catches: a plugin's pytest.ini missing the per-test timeout that stops a hung test.
        for name in ("omi-board", "omi-squad", "omi-skills", "omi-lint"):
            with self.subTest(name):
                text = (PLUGIN.parent / name / "pytest.ini").read_text(encoding="utf-8")
                collapsed = " ".join(text.split())
                self.assertIn("faulthandler_timeout = 300", collapsed)
                self.assertIn("faulthandler_exit_on_timeout = true", collapsed)

    def test_engineer_template_says_what_to_do_after_a_timeout(self):
        # Catches: an engineer repeating the same hung run unchanged after a shell timeout killed it.
        text = (PLUGIN / "templates" / "engineer" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("never repeat it as it was", " ".join(text.split()))

    def test_templates_short(self):
        for role in ("main", "engineer", "reviewer"):
            with self.subTest(role):
                text = (PLUGIN / "templates" / role / "AGENTS.md").read_text(encoding="utf-8")
                self.assertLessEqual(len(text.strip().splitlines()), 40)
                self.assertIn(f"Role: {'main' if role == 'main' else 'omi-' + role}", text)


if __name__ == "__main__":
    unittest.main()
