"""gate_job.py on real git repos: the same script runs inside the containers."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from helpers import JOBS, JobRepos, git, job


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
                         (0, {"empty": True, "patch_id": None, "browser_files": [], "files": [], "deleted": []}))
        self.assertFalse(self.gate("change", "--branch", "task/OMI-1")[1]["empty"])

    def test_change_splits_existing_and_deleted_paths(self):
        # Catches: the related command naming a file the branch deleted, or missing a test the branch added.
        self.task_commit("OMI-2", {"tests/test_a.py": "base\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        path, _ = self.clone("OMI-1")
        git(path, "mv", "tests/test_a.py", "tests/test_b.py")
        (path / "b.txt").unlink()
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", "feat: delete b and rename test")
        job("slot_job", "finish", "--repo", path, "--branch", "task/OMI-1", "--message", "chore: x")
        _, data = self.gate("change", "--branch", "task/OMI-1")
        self.assertEqual(data["files"], ["tests/test_b.py"])
        self.assertEqual(data["deleted"], ["b.txt", "tests/test_a.py"])

    def test_change_keeps_non_ascii_names_unquoted(self):
        # Catches: core.quotepath quoting a changed non-ASCII path so the related command cannot name it.
        self.task_commit("OMI-1", {"tests/test_é.py": "1\n"})
        _, data = self.gate("change", "--branch", "task/OMI-1")
        self.assertEqual(data["files"], ["tests/test_é.py"])
        self.assertEqual(data["deleted"], [])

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

    def test_linter_output_cannot_close_the_engineer_code_fence(self):
        # Catches: a linter printing ``` closing the gate's `linter_output` fence early (F-284).
        noise = "sys.stderr.write('line 1\\n```\\nline 3\\n')\n"
        _, data = self._lint(noise + "print(json.dumps({'change': [{'rule': 'linters'}]}))\nsys.exit(1)\n")
        self.assertNotIn("```", data["linter_output"])
        self.assertIn("line 1", data["linter_output"])
        self.assertIn("line 3", data["linter_output"])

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

    def test_verify_reports_the_seconds_it_took(self):
        log = self.tmp / "gate.log"
        code, data = job("gate_job", "verify", "--cwd", self.tmp, "--log", log, "--",
                         f"{sys.executable} -c \"import time; time.sleep(1.1)\"")
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertIsInstance(data["seconds"], int)
        self.assertGreaterEqual(data["seconds"], 1)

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


class RunJob(JobRepos):
    """fake_jobs.run_job: the job scripts in this process answer as their scripts do."""

    def assert_same(self, code, name, *argv, env=None):
        from fake_jobs import run_job
        script = subprocess.run([sys.executable, str(JOBS / f"{name}.py"), *map(str, argv)],
                                capture_output=True, text=True, encoding="utf-8",
                                env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})})
        here = run_job(name, list(map(str, argv)), env)
        self.assertEqual(script.returncode, code, script.stderr)
        self.assertEqual((here.returncode, here.stdout, here.stderr),
                         (script.returncode, script.stdout, script.stderr))
        return here

    def test_a_job_that_works_is_the_same(self):
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        here = self.assert_same(0, "gate_job", "change", "--repo", self.tmp / "OMI-1", "--branch", "task/OMI-1")
        self.assertFalse(json.loads(here.stdout)["empty"])

    def test_a_job_error_is_exit_1_error_json(self):
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        here = self.assert_same(1, "gate_job", "rebase", "--repo", self.tmp / "OMI-1", "--branch", "task/missing")
        self.assertEqual(json.loads(here.stdout), {"error": "task/missing is not on the hub"})

    def test_an_argparse_usage_error_is_exit_2_on_stderr(self):
        here = self.assert_same(2, "gate_job", "nosuch")
        self.assertEqual(here.stdout, "")
        self.assertIn("invalid choice: 'nosuch'", here.stderr)

    def test_an_unexpected_exception_is_exit_1_with_traceback(self):
        from fake_jobs import run_job
        argv = ["verify", "--cwd", str(self.tmp / "missing"), "--log", str(self.tmp / "gate.log"), "--", "echo x"]
        before = sys.argv, sys.stdout, sys.stderr, dict(os.environ)
        script = subprocess.run([sys.executable, str(JOBS / "gate_job.py"), *argv], capture_output=True, text=True)
        here = run_job("gate_job", argv)
        self.assertEqual(script.returncode, 1)
        self.assertIn("FileNotFoundError", script.stderr)
        self.assertEqual((here.returncode, here.stdout), (1, script.stdout))
        self.assertIn("Traceback", here.stderr)
        self.assertIn("FileNotFoundError", here.stderr)
        self.assertEqual((sys.argv, sys.stdout, sys.stderr, os.environ), before)

    def test_env_is_seen_by_the_job_and_restored(self):
        script = self.tmp / "lint" / "scripts" / "omi-lint.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("import json, os, sys\n"
                          "print(json.dumps({'change': [], 'seen': os.environ.get('OMI_TEST_ENV')}))\n",
                          encoding="utf-8")
        env = {"OMI_LINT_DIR": str(self.tmp / "lint"), "OMI_TEST_ENV": "välue"}
        before = dict(os.environ)
        here = self.assert_same(0, "gate_job", "lint", "--root", "/w", "--task", "/r/lint.json", env=env)
        self.assertEqual(json.loads(here.stdout)["seen"], "välue")
        self.assertEqual(os.environ, before)

    def _lint_script(self, body):
        script = self.tmp / "lint" / "scripts" / "omi-lint.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("import json, os, sys\n" + body, encoding="utf-8")
        return {"OMI_LINT_DIR": str(self.tmp / "lint")}

    def test_env_sets_a_new_key_only_for_the_job(self):
        env = self._lint_script("print(json.dumps({'change': [], 'seen': os.environ.get('OMI_NEW_KEY')}))\n")
        env["OMI_NEW_KEY"] = "välue"
        code, data = job("gate_job", "lint", "--root", "/w", "--task", "/r/lint.json", env=env)
        self.assertEqual((code, data["seen"]), (0, "välue"))
        self.assertNotIn("OMI_NEW_KEY", os.environ)

    def test_env_replaces_an_existing_key_only_for_the_job(self):
        env = self._lint_script("print(json.dumps({'change': [], 'seen': os.environ['OMI_EXISTING_KEY']}))\n")
        with mock.patch.dict(os.environ, {"OMI_EXISTING_KEY": "old"}):
            env["OMI_EXISTING_KEY"] = "new"
            code, data = job("gate_job", "lint", "--root", "/w", "--task", "/r/lint.json", env=env)
            self.assertEqual((code, data["seen"]), (0, "new"))
            self.assertEqual(os.environ["OMI_EXISTING_KEY"], "old")

    def test_env_leaves_other_changes_made_during_the_job(self):
        # Catches: restoring os.environ by clearing and refilling a snapshot, losing another thread's variable.
        import fake_jobs
        os.environ.pop("OMI_SIDE_EFFECT", None)
        self.addCleanup(os.environ.pop, "OMI_SIDE_EFFECT", None)
        real = fake_jobs.runpy.run_path

        def during(path, **kwargs):
            os.environ["OMI_SIDE_EFFECT"] = "kept"
            return real(path, **kwargs)

        with mock.patch.object(fake_jobs.runpy, "run_path", during):
            code, _ = job("slot_job", "prepare", "--repo", self.tmp / "fresh", "--hub", self.hub,
                          "--branch", "develop", env={"OMI_TEST_ENV": "x"})
        self.assertEqual(code, 0)
        self.assertEqual(os.environ["OMI_SIDE_EFFECT"], "kept")
        self.assertNotIn("OMI_TEST_ENV", os.environ)

    def test_one_call_at_a_time(self):
        # Catches: two threads' jobs inside the process together, one restoring the other's streams or argv.
        from fake_jobs import run_job, runpy
        active, most, real = [], [], runpy.run_path

        def wrapped(path, **kwargs):
            active.append(1)
            most.append(len(active))
            threading.Event().wait(0.02)
            active.pop()
            return real(path, **kwargs)

        with mock.patch.object(runpy, "run_path", wrapped):
            threads = [threading.Thread(target=lambda n=n: run_job("gate_job", ["nosuch", n])) for n in "abcd"]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(max(most), 1)

    def test_helpers_job_uses_the_process_except_verify(self):
        # Catches: helpers.job going back to a new Python for every job, or verify holding the job lock.
        import helpers
        real = subprocess.run
        starts = []

        def spy(argv, *args, **kwargs):
            if argv and any(str(JOBS) in str(a) for a in argv[:2]):
                starts.append(list(argv))
            return real(argv, *args, **kwargs)

        self.task_commit("OMI-1", {"a.txt": "1\n"})
        with mock.patch.object(helpers.subprocess, "run", spy):
            self.assertEqual(job("gate_job", "change", "--repo", self.tmp / "OMI-1",
                                 "--branch", "task/OMI-1")[0], 0)
            self.assertEqual(starts, [])
            code, data = job("gate_job", "verify", "--cwd", self.tmp, "--log", self.tmp / "gate.log",
                             "--", f"{sys.executable} -c \"print('ok')\"")
            self.assertEqual((code, data["ok"]), (0, True))
            self.assertEqual(len(starts), 1)

    def test_fake_squad_exec_uses_run_job_except_verify(self):
        # Catches: FakeSquad.exec_ going back to a new Python for every job, or verify holding the job lock.
        import fake_squad
        from fake_squad import FakeSquad
        real = subprocess.run
        starts = []

        def spy(argv, *args, **kwargs):
            if argv and any(str(JOBS) in str(a) for a in argv[:2]):
                starts.append(list(argv))
            return real(argv, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSquad(Path(tmp))
            slot = fake.cname("gate")
            with mock.patch.object(fake_squad, "run_job", wraps=fake_squad.run_job) as runs, \
                    mock.patch.object(subprocess, "run", spy):
                prepared = fake.exec_(slot, ["python3", "/opt/omi/jobs/slot_job.py", "prepare",
                                             "--repo", "/ws/sandbox/api", "--hub", str(self.hub),
                                             "--branch", "develop"], check=False)
                self.assertEqual(prepared.returncode, 0, prepared.stderr)
                changed = fake.exec_(slot, ["python3", "/opt/omi/jobs/gate_job.py", "change",
                                            "--repo", "/ws/sandbox/api", "--branch", "develop"], check=False)
                self.assertEqual(changed.returncode, 0, changed.stderr)
                self.assertEqual(runs.call_count, 2)
                self.assertEqual(starts, [])
                verified = fake.exec_(slot, ["python3", "/opt/omi/jobs/gate_job.py", "verify",
                                             "--cwd", "/ws", "--log", "/runs/v.log", "--",
                                             f'{sys.executable} -c "print(1)"'], check=False)
                self.assertEqual(verified.returncode, 0, verified.stderr)
                self.assertEqual(runs.call_count, 2)
                self.assertEqual(len(starts), 1)


if __name__ == "__main__":
    unittest.main()
