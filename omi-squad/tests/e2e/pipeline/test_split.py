"""`split` on a stopped task, with the real board and a real hub: the first sub-task goes on with the work."""
import sqlite3
import unittest
from contextlib import closing

from fake_squad import PipelineBase
from helpers import git, run_cli
from omi_squad.entry import wiring
from omi_squad.pipeline.use_cases.run import run
from omi_squad.plan.use_cases.init import init
from omi_squad.shared.adapters.run_state import RunState

PLAN = "docs/plans/q.md"
TASK = """
### Task {number}: {title}

**Depends:** none · **Risk:** medium

**Files:**
- Modify: `{path}`

- [ ] **Step 1: Write the failing test.**
"""


class SplitStopped(PipelineBase):
    def _import(self, *tasks):
        text = "# Split Plan\n" + "".join(TASK.format(number=n, title=t, path=path) for n, t, path in tasks)
        (self.sq.root / PLAN).write_text(text, encoding="utf-8")
        created = self.board.call("import-plan", PLAN, "--repo", "sandbox/api")["created"]
        self.board.call("doc", "approve", PLAN, "--no-review", "test")
        init(wiring.plan_ports(self.sq, self.board), self.sq, PLAN)
        return created

    def _stopped(self, first_path="a.go"):
        """Task 5 stopped with findings after one commit on a.go, then split in the plan: (5, 5.1, 5.2)."""
        _, group = self._import((5, "Big", "a.go"))
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: risk: unchecked error", "No findings.")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, [group])), [(group, "findings")])
        first, second = self._import((5, "Big", "a.go"), ("5.1", "First", first_path), ("5.2", "Second", "shared.go"))
        return group, first, second

    def _branches(self):
        return git(self.fake.hub(), "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads")

    def test_split_keeps_the_commits(self):
        # Catches: the work of a stopped task lost or redone by its first sub-task, its session dropped, the go-on
        # counted as an attempt, or the second sub-task starting from the first one's branch.
        group, first, second = self._stopped()
        commit = git(self.fake.hub(), "rev-parse", f"task/{group}")
        code, out, err = run_cli(self.sq.root, "split", group)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), f"{group} split: {first} goes on with its branch, commits and session; "
                                      f"next: omi_squad.py fix {first} .omi/squad/runs/{first}/fix-1.md")
        self.assertEqual(git(self.fake.hub(), "rev-parse", f"task/{first}"), commit)
        self.assertNotIn(f"task/{group} ", self._branches())

        code, out, err = run_cli(self.sq.root, "fix", first, f".omi/squad/runs/{first}/fix-1.md")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"{first} merged:", out)
        resumed = self.fake.harness_argvs()[-1]
        self.assertIn("s-1", resumed)
        self.assertIn(f"/runs/{first}/fix-1.md", " ".join(resumed))
        self.assertEqual(RunState(self.sq).load(first)["attempts"], 0)
        self.assertIn(f"feat: {group}", git(self.fake.hub(), "log", "--format=%s", "develop"))
        self.assertEqual(len(self.board.call("agent-run", "list", first)["runs"]), 2)   # its engineer and reviewer

        develop, seen = git(self.fake.hub(), "rev-parse", "develop"), []
        self.fake.agent = self.fake.agent_writes(
            lambda key: {"shared.go": "package a // second\n"},
            also=lambda key, cwd: seen.append(git(cwd, "rev-parse", "HEAD")))
        self.assertEqual(self.kinds(run(self.ports(), self.sq, [second])), [(second, "merged")])
        self.assertEqual(seen[0], develop)
        self.assertEqual(self.board.show(group)["status"], "done")

    def test_split_names_the_missing_file(self):
        # Catches: a first sub-task that takes over a commit outside its Files and then fails its gate.
        group, first, _ = self._stopped(first_path="shared.go")
        before = (self._branches(), self.board.show(group), self.board.show(first), RunState(self.sq).load(group))
        code, _, err = run_cli(self.sq.root, "split", group)
        self.assertEqual(code, 1)
        self.assertEqual(err.strip(), f"omi-squad: {first} misses files that {group} changed: a.go; "
                                      f"add them to its Files")
        self.assertEqual((self._branches(), self.board.show(group), self.board.show(first),
                          RunState(self.sq).load(group)), before)
        self.assertFalse((self.fake.runs(first) / "fix-1.md").exists())

    def test_split_on_a_running_item(self):
        # Catches: a split taking the branch away from an engineer or a gate at work.
        group, first, _ = self._stopped()
        # The board lets no command put a group at a running stage: write it as an older board could have left it.
        with closing(sqlite3.connect(self.sq.root / ".omi" / "board" / "board.db")) as db, db:
            db.execute("UPDATE items SET stage='gate' WHERE key=?", (group,))
        before = self._branches()
        code, _, err = run_cli(self.sq.root, "split", group)
        self.assertEqual(code, 1)
        self.assertEqual(err.strip(), f"omi-squad: {group} is running (stage gate): wait for its stop line")
        self.assertEqual(self._branches(), before)
        self.assertEqual(self.board.show(first)["status"], "todo")


if __name__ == "__main__":
    unittest.main()
