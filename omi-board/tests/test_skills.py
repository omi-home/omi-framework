"""The `board` skill: valid frontmatter, short body, and every command it names exists in the CLI."""
import re
import unittest

from helpers import PLUGIN
from omi_board.entry.cli import main as cli

SKILL = PLUGIN / "skills" / "board" / "SKILL.md"


def _split(text):
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise AssertionError("SKILL.md has no frontmatter block")
    return m.group(1), m.group(2)


def _commands(parser):
    """Top-level command names, plus 'finding <action>' pairs."""
    names = set()
    for action in parser._subparsers._group_actions:
        for name, sub in action.choices.items():
            names.add(name)
            if sub._subparsers:
                for inner in sub._subparsers._group_actions:
                    names.update(f"{name} {n}" for n in inner.choices)
    return names


class Skill(unittest.TestCase):
    def test_skill_frontmatter_and_commands(self):
        # Catches: a skill teaching a command or flag the CLI does not have, or a bloated body.
        front, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertRegex(front, r"(?m)^name: board$")
        self.assertIn("Use when", front); self.assertIn("Not for:", front); self.assertIn("Từ khoá:", front)
        self.assertLessEqual(len(body.strip().splitlines()), 80)
        known = _commands(cli.build_parser())
        for needed in ("import-plan", "finding add", "list", "show", "web", "template", "doc approve", "doc list", "doc diff"):
            self.assertIn(needed, known)
            self.assertIn(f"<omi-board> {needed}", body)
        for line in ("**Epic:**", "**Milestone:**", "**Type:**"):
            self.assertIn(line, body)
        for used in re.findall(r"<omi-board> ([a-z-]+(?: (?:add|list|show|match|plan|release|resolve|dismiss|close|next|requeue|done))?)", body):
            first = used.split()[0]
            self.assertTrue(used in known or first in known, used)

    def test_doc_approve_shows_repo_for_plans(self):
        # Catches: the skill approving a plan without --repo, so the Files check never runs.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("<omi-board> doc approve docs/plans/<plan>.md --repo <repo>", body)
        self.assertIn("refuses on a missing test", body)

    def test_doc_approve_names_no_review_override(self):
        # Catches: the board skill not saying how a plan without a review is approved.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("--no-review", body)

    def test_only_nit_findings_are_attached(self):
        # Catches: a `risk` finding reaching an engineer through `finding match` instead of a plan task.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("only `nit`", body)

    def test_new_tasks_of_a_started_plan_come_in_ready(self):
        # Catches: import-plan creating a stageless task for a plan the squad already started, or a ready task
        # starting without a prior files-check.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("new tasks of a plan the squad already started come in ready", body)
        self.assertIn("can run at once", body)
        self.assertIn("run `files-check` on the plan before `doc approve`", body)

    def test_outside_files_findings_are_not_attached(self):
        # Catches: a finding marked `outside Files:` attached by itself to a task that does not list that path.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("outside Files:", body)
        self.assertIn("finding release F-7 --outside <path>", body)
        self.assertIn("--outside", body)

    def test_framework_triages_field_feedback(self):
        # Catches: field-feedback reports piling up on the framework board without a session-start triage.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("<omi-board> feedback list --status new", body)
        self.assertNotIn("list --label field-feedback", body)
        self.assertIn("**Fixes:** FB-", body)
        self.assertIn("<omi-board> feedback plan", body)
        self.assertIn("<omi-board> feedback same", body)
        self.assertIn("<omi-board> feedback dismiss", body)
        self.assertIn("<omi-board> field-feedback add --kind idea", body)

    def test_skill_closes_a_planned_feature_by_hand(self):
        # Catches: the board skill leaving a plan's feature in_review with no way to close it without omi-squad.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        flat = " ".join(body.split())
        sentences = re.split(r"(?<=[.!?])\s+", flat)
        self.assertTrue(any("in_review" in s and "move <KEY> --status done" in s for s in sentences))

    def test_the_skill_says_how_to_split(self):
        # Catches: a bug split without Files, or a parent run as a task after being split.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        bullet = next(line for line in body.splitlines()
                      if "--parent OMI-<bug> --file modify:<path>" in line)
        self.assertIn("splits a bug or a task without a plan", bullet)
        self.assertIn("never run", bullet)
        self.assertIn("done with its last sub-task", bullet)
        import_bullet = body.partition("- **After the user approves a plan:**")[2].split("\n\n")[0]
        self.assertIn("### Task <n>.<m>:", import_bullet)
        self.assertIn("becomes a sub-task", import_bullet)

    def test_squad_config_account_commands_exist(self):
        # Catches: the skill teaching an account command the CLI renamed (probe became refresh).
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        parser = cli.build_parser()
        squad = parser._subparsers._group_actions[0].choices["squad-config"]
        account = squad._subparsers._group_actions[0].choices["account"]
        known = set(account._subparsers._group_actions[0].choices)
        used = re.findall(r"squad-config account ([a-z-]+)", body)
        self.assertIn("refresh", used)
        for verb in used:
            self.assertIn(verb, known)


    def test_skill_teaches_the_quota_source_flags(self):
        # Catches: the skill naming a quota flag the account edit command does not take.
        _, body = _split(SKILL.read_text(encoding="utf-8"))
        self.assertIn("--quota-source", body)
        squad = cli.build_parser()._subparsers._group_actions[0].choices["squad-config"]
        account = squad._subparsers._group_actions[0].choices["account"]
        edit = account._subparsers._group_actions[0].choices["edit"]
        flags = {o for a in edit._actions for o in a.option_strings}
        for flag in re.findall(r"(--quota-[a-z]+|--min-balance)", body):
            self.assertIn(flag, flags)

if __name__ == "__main__":
    unittest.main()
