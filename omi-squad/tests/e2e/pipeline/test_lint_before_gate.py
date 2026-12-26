"""A file outside Files goes back to the engineer's session before the gate, with this checkout's omi-lint."""
import json

from fake_squad import PipelineBase, add_account
from omi_squad.pipeline.use_cases.run_task import run_task
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.run_state import RunState


class LintBeforeGate(PipelineBase):
    def _undone_before_the_gate(self, profile, argvs, session):
        self.fake.lint_plan = self.fake.engineer_lint_plan = None
        path = self.sq.root / ".omi" / "omi-setting.json"
        setting = json.loads(path.read_text(encoding="utf-8"))
        setting["skills"]["mode"] = "warn"   # the fixture's flat Go files break the layout rule of the tree
        path.write_text(json.dumps(setting), encoding="utf-8")
        self.board.call("edit", "OMI-2", "--file", "create:a.go")
        seen = []

        def agent(slot, argv, cwd):
            if "lint-1.md" not in " ".join(argv):
                files, also = {"a.go": "package a // done\n", "extra.go": "package a\n"}, None
            else:
                seen.append((self.fake.runs("OMI-2") / "lint-1.md").read_text(encoding="utf-8"))
                files, also = {}, lambda key, cwd: (cwd / "extra.go").unlink()
            return self.fake.agent_writes(files, also=also)(slot, argv, cwd)

        self.fake.agent = agent
        stop = run_task(self.ports(), self.sq, "OMI-2", profile=profile)
        summary = (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8")
        self.assertEqual(stop.kind, "merged", f"{stop.detail}\n{summary}")
        self.assertEqual(len(seen), 1)
        self.assertIn("\n- extra.go: [scope] ", seen[0])
        self.assertEqual(len(argvs()), 2)
        self.assertIn(session, argvs()[1])   # resumed, not run fresh
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)
        self.assertEqual(summary.count("## Gate"), 1)
        self.assertIn("lint: ok", summary)
        self.assertIn("lint returns: 1", summary)

    def test_claudecode_engineer(self):
        # Catches: the job, lint.json or the message not fitting the real omi-lint, so the first gate refuses.
        self._undone_before_the_gate("engineer", self.fake.harness_argvs, "s-1")

    def test_opencode_engineer(self):
        # Catches: the return working only for the harness of the default profiles.
        add_account(self.sq.root, "gw", "sk-gw", "--kind", "api", "--protocol", "openai-chat",
                    "--base-url", "https://gw/v1")
        self.board.call("squad-config", "account", "models", "gw", "--add", "m1")
        self.board.call("squad-config", "profile", "add", "engineer-oc", "--role", "engineer", "--model", "m1",
                        "--effort", "medium", "--account", "gw", "--harness", "opencode")
        self.sq = settings_file.load(self.sq.root)
        self._undone_before_the_gate("engineer-oc", self.fake.opencode_argvs, "ses_abc")
