"""gate_job.py on real git repos: the same script runs inside the containers."""
import sys
import unittest

from helpers import JobRepos, git, job


class GateJob(JobRepos):
    def test_change_patch_id_survives_rebase(self):
        # Catches: patch_id missing, or changing when develop moves with unrelated commits.
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        _, before = self.gate("change", "--branch", "task/OMI-1")
        self.assertTrue(before["patch_id"])
        self.task_commit("OMI-2", {"b.txt": "2\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        self.assertTrue(self.gate("rebase", "--branch", "task/OMI-1")[1]["ok"])
        _, after = self.gate("change", "--branch", "task/OMI-1")
        self.assertEqual(after["patch_id"], before["patch_id"])

    def test_change_of_a_branch_equal_to_base_is_empty(self):
        # Catches: a branch with nothing committed passing the gate, then wasting a review and a merge.
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        self.assertEqual(self.gate("change", "--branch", "develop"),
                         (0, {"empty": True, "patch_id": None, "browser_files": []}))
        self.assertFalse(self.gate("change", "--branch", "task/OMI-1")[1]["empty"])

    def test_change_lists_the_browser_files_of_the_branch(self):
        # Catches: the gate losing the browser steps, or reading them from the clone's working tree.
        self.task_commit("OMI-1", {"tests/web/page.browser.mjs": "1\n", "tests/web/page.test.mjs": "2\n"})
        self.assertEqual(self.gate("change", "--branch", "task/OMI-1")[1]["browser_files"],
                         ["tests/web/page.browser.mjs"])
        self.assertEqual(self.gate("change", "--branch", "develop")[1]["browser_files"], [])

    def _lint(self, body):
        """The `lint` job with a scripted omi-lint whose source is `body`."""
        script = self.tmp / "lint" / "scripts" / "omi-lint.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("import json, sys\n" + body, encoding="utf-8")
        return job("gate_job", "lint", "--root", "/w", "--task", "/r/lint.json",
                   env={"OMI_LINT_DIR": str(self.tmp / "lint")})

    def test_lint_returns_the_payload_with_the_verdict(self):
        for code in (0, 1):
            with self.subTest(exit=code):
                self.assertEqual(self._lint("print(json.dumps({'change': [], 'argv': sys.argv[1:]}))\n"
                                            f"sys.exit({code})\n"),
                                 (0, {"ok": code == 0, "change": [],
                                      "argv": ["check", "--root", "/w", "--task", "/r/lint.json", "--json"]}))

    def test_lint_exit_2_is_an_error_with_the_last_line(self):
        # Catches: a broken lint.json or a failed git call going on as a pass, or as the engineer's fault.
        self.assertEqual(self._lint("print(json.dumps({'change': []}))\n"
                                    "sys.stderr.write('usage\\nomi-lint: lint.json: must be an object\\n')\nsys.exit(2)\n"),
                         (1, {"error": "omi-lint: lint.json: must be an object"}))

    def test_lint_unknown_argument_names_the_update(self):
        code, data = self._lint("sys.stderr.write('omi-check: error: unrecognized arguments: --task x\\n')\nsys.exit(2)\n")
        self.assertEqual((code, data["error"]), (1, "omi-check: error: unrecognized arguments: --task x; update it: "
                                                    "claude plugin update omi-lint@omi-framework"))

    def test_lint_verdict_without_the_change_names_the_update(self):
        # Catches: an omi-lint before `--task` (argparse took it for `--tasks`, exit 0) passing the change unchecked.
        code, data = self._lint("print(json.dumps({'new': [], 'baselined': 0}))\n")
        self.assertEqual(code, 1)
        self.assertIn("update it: claude plugin update omi-lint@omi-framework", data["error"])

    def test_lint_crash_is_an_error(self):
        # Catches: a traceback, which also exits 1, read as a verdict.
        self.assertEqual(self._lint("raise RuntimeError('boom')\n"), (1, {"error": "RuntimeError: boom"}))

    def test_lint_adds_the_linters_last_lines(self):
        # Catches: a linter's refusal reaching the engineer without what the linter said.
        noise = "sys.stderr.write(''.join(f'line {n}\\n' for n in range(45)))\n"
        _, data = self._lint(noise + "print(json.dumps({'change': [{'rule': 'linters'}]}))\nsys.exit(1)\n")
        self.assertEqual(data["linter_output"], "\n".join(f"line {n}" for n in range(5, 45)))
        _, data = self._lint(noise + "print(json.dumps({'change': [{'rule': 'scope'}]}))\nsys.exit(1)\n")
        self.assertNotIn("linter_output", data)

    def test_rebase_noop_and_linear(self):
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        _, data = self.gate("rebase", "--branch", "task/OMI-1")
        self.assertTrue(data["ok"]); self.assertTrue(data["noop"])
        self.task_commit("OMI-2", {"b.txt": "2\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        _, data = self.gate("rebase", "--branch", "task/OMI-1")
        self.assertTrue(data["ok"]); self.assertFalse(data["noop"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), data["head_sha"])
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-1")[1]["ok"])
        self.assertEqual(git(self.hub, "log", "--merges", "--oneline", "develop"), "")

    def test_rebase_lockfile_regenerated(self):
        # Review Focus 3: a conflict only in a lockfile is regenerated, not merged as text.
        self.task_commit("OMI-1", {"go.sum": "task\n"})
        self.task_commit("OMI-2", {"go.sum": "develop\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        cmd = sys.executable + " -c \"open('go.sum','w').write('regen')\""
        _, data = self.gate("rebase", "--branch", "task/OMI-1", env={"OMI_LOCKFILE_CMD_go.sum": cmd})
        self.assertTrue(data["ok"], data)
        self.assertEqual(git(self.hub, "show", "task/OMI-1:go.sum"), "regen")

    def test_lockfile_command_fails_aborts_cleanly(self):
        # Catches: a failing regeneration leaving the gate clone stuck mid-rebase for the next task.
        self.task_commit("OMI-1", {"go.sum": "task\n"})
        before = git(self.hub, "rev-parse", "task/OMI-1")
        self.task_commit("OMI-2", {"go.sum": "develop\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        code, data = self.gate("rebase", "--branch", "task/OMI-1",
                               env={"OMI_LOCKFILE_CMD_go.sum": f"{sys.executable} -c \"raise SystemExit(4)\""})
        self.assertEqual(code, 1)
        self.assertIn("failed", data["error"])
        self.assertFalse((self.tmp / "gate" / ".git" / "rebase-merge").exists())
        self.assertEqual(git(self.tmp / "gate", "status", "--porcelain"), "")
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), before)

    def test_rebase_real_conflict_aborts(self):
        # Review Focus 3: any other conflict aborts and leaves the branch exactly as it was.
        self.task_commit("OMI-1", {"a.txt": "task\n"})
        before = git(self.hub, "rev-parse", "task/OMI-1")
        self.task_commit("OMI-2", {"a.txt": "develop\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        _, data = self.gate("rebase", "--branch", "task/OMI-1")
        self.assertFalse(data["ok"])
        self.assertEqual(data["conflicts"], ["a.txt"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), before)
        self.assertEqual(git(self.tmp / "gate", "status", "--porcelain"), "")

    def test_ff_only_moves_forward(self):
        # Review Focus 2: develop on the hub only ever moves by fast-forward.
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        self.task_commit("OMI-2", {"b.txt": "2\n"})
        code, first = self.gate("ff", "--branch", "task/OMI-1")
        self.assertEqual(code, 0)
        self.assertTrue(first["ok"])
        self.assertEqual(git(self.hub, "rev-parse", "develop"), first["develop_sha"])
        self.assertNotIn("task/OMI-1", git(self.hub, "branch"))
        _, second = self.gate("ff", "--branch", "task/OMI-2")
        self.assertEqual(second, {"ok": False, "error": "develop moved"})
        self.assertTrue(self.gate("rebase", "--branch", "task/OMI-2")[1]["ok"])
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        log = git(self.hub, "log", "--format=%s", "develop").splitlines()
        self.assertEqual(log[:2], ["feat: OMI-2", "feat: OMI-1"])
        self.assertEqual(git(self.hub, "log", "--merges", "--oneline", "develop"), "")

    def test_verify_logs(self):
        log = self.tmp / "logs" / "gate.log"
        code, data = job("gate_job", "verify", "--cwd", self.tmp, "--log", log, "--",
                         f"{sys.executable} -c \"import sys; print('x'); sys.exit(3)\"")
        self.assertEqual(code, 0)
        self.assertFalse(data["ok"])
        self.assertEqual(data["exit"], 3)
        self.assertIn("x", data["tail"])
        self.assertIn("x", log.read_text(encoding="utf-8"))

    def test_verify_deletes_an_old_coverage_file(self):
        # Catches: a coverage file left by an earlier run read as this run's.
        (self.tmp / "app").mkdir()
        (self.tmp / "app" / "cover.out").write_text("old", encoding="utf-8")
        code, data = job("gate_job", "verify", "--cwd", self.tmp / "app", "--log", self.tmp / "gate.log",
                         "--coverage", "cover.out", "--",
                         f"{sys.executable} -c \"import os; print(os.path.exists('cover.out'))\"")
        self.assertEqual((code, data["ok"], data["tail"]), (0, True, "False"))
        self.assertFalse((self.tmp / "app" / "cover.out").exists())

    def _untested(self, body):
        """The `untested` job with a scripted omi-lint whose source is `body`."""
        script = self.tmp / "lint" / "scripts" / "omi-lint.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("import json, sys\n" + body, encoding="utf-8")
        return job("gate_job", "untested", "--root", "/w", "--task", "/r/lint.json", "--app", "p/api",
                   "--coverage", "/w/p/api/c.out", env={"OMI_LINT_DIR": str(self.tmp / "lint")})

    def test_untested_returns_the_places(self):
        self.assertEqual(self._untested("print(json.dumps({'untested': [sys.argv[1:]]}))\n"),
                         (0, {"untested": [["untested", "--root", "/w", "--task", "/r/lint.json", "--app", "p/api",
                                            "--coverage", "/w/p/api/c.out", "--json"]], "error": None}))

    def test_untested_failures_are_named_not_raised(self):
        # Catches: a report-only step failing the gate: a bad coverage file, an older omi-lint, broken output.
        cases = {
            "sys.stderr.write('omi-lint: coverage: not a Go coverprofile or lcov file\\n')\nsys.exit(2)\n":
                "omi-lint: coverage: not a Go coverprofile or lcov file",
            "sys.stderr.write(\"usage\\nomi-lint.py: error: argument command: invalid choice: 'untested'\\n\")\n"
            "sys.exit(2)\n": "omi-lint.py: error: argument command: invalid choice: 'untested'",
            "print(json.dumps({'untested': []}))\nsys.exit(2)\n": "omi-lint: exit 2",
            "print('not json')\n": "omi-lint: exit 0",
            "print(json.dumps({'new': []}))\n": "omi-lint: exit 0",
            "raise RuntimeError('boom')\n": "RuntimeError: boom",
        }
        for body, error in cases.items():
            with self.subTest(error):
                self.assertEqual(self._untested(body), (0, {"untested": [], "error": error}))

    def test_bad_branch_is_error_json(self):
        code, data = self.gate("rebase", "--branch", "task/missing")
        self.assertEqual(code, 1)
        self.assertIn("error", data)


if __name__ == "__main__":
    unittest.main()
