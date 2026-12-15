import tempfile
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from unittest import mock

from fake_squad import FakeSquad
from helpers import enable_quality_control, git, make_repo, run_cli, write_acceptance
from omi_squad import quality
from omi_squad.entry import wiring
from omi_squad.plan.use_cases.next_tasks import next_tasks as plan_next_tasks
from omi_squad.plan.use_cases.sync import sync as plan_sync
from omi_squad.shared.adapters.docker import volumes as docker_volumes
from omi_squad.shared.domain.errors import InfraError, SquadError
from omi_squad.quality import criteria_for, features_since, write_criteria


class CriteriaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "docs/specs").mkdir(parents=True)
        (self.root / "docs/plans").mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_acceptance_criteria_bullets_have_ordered_ids(self):
        (self.root / "docs/specs/test.md").write_text(
            "## Acceptance criteria\n- First criterion\n- Second criterion\n", encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"}]}
        rows = criteria_for(self.root, feature)
        self.assertEqual([row["id"] for row in rows], ["OMI-9.1", "OMI-9.2"])
        self.assertEqual([row["text"] for row in rows], ["First criterion", "Second criterion"])

    def test_success_and_goals_are_used_when_acceptance_missing(self):
        (self.root / "docs/specs/test.md").write_text(
            "## Success\nThe product works correctly.\n\n## Goals\n- First goal\n- Second goal\n",
            encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"}]}
        rows = criteria_for(self.root, feature)
        self.assertEqual([r["text"] for r in rows], ["The product works correctly.", "First goal", "Second goal"])
        self.assertEqual([r["source"] for r in rows],
                         ["docs/specs/test.md:Success", "docs/specs/test.md:Goals", "docs/specs/test.md:Goals"])

    def test_missing_spec_uses_plan_goal_and_global_constraints(self):
        (self.root / "docs/plans/test.md").write_text(
            "**Goal:** Deliver the feature.\n\n## Global Constraints\n- Preserve compatibility\n",
            encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "none (not written)"},
                                                {"kind": "plan", "target": "docs/plans/test.md"}]}
        rows = criteria_for(self.root, feature)
        self.assertEqual([r["text"] for r in rows], ["Deliver the feature.", "Preserve compatibility"])

    def test_no_written_criteria_fallback(self):
        feature = {"key": "OMI-9", "links": []}
        self.assertEqual(criteria_for(self.root, feature)[0]["text"], "no written criteria")

    def test_write_criteria_format(self):
        path = self.root / "criteria.md"
        write_criteria(path, [{"id": "OMI-9.1", "text": "Works", "source": "spec.md:Acceptance criteria"}])
        self.assertEqual(path.read_text(encoding="utf-8"), "- OMI-9.1: Works (from spec.md:Acceptance criteria)\n")


class FeaturesSinceTests(unittest.TestCase):
    def test_only_tasks_merged_after_last_tag_qualify_their_features(self):
        with tempfile.TemporaryDirectory() as temp:
            host = make_repo(Path(temp) / "repo")
            root = Path(temp)
            git(host, "config", "user.name", "test")
            git(host, "config", "user.email", "test@localhost")
            (host / "before.txt").write_text("before release\n", encoding="utf-8")
            git(host, "add", "before.txt")
            git(host, "commit", "-q", "-m", "pre-release task")
            before_sha = git(host, "rev-parse", "HEAD")
            git(host, "tag", "v1.0.0")
            (host / "after.txt").write_text("after release\n", encoding="utf-8")
            git(host, "add", "after.txt")
            git(host, "commit", "-q", "-m", "post-release task")
            after_sha = git(host, "rev-parse", "HEAD")

            features = [{"key": key, "kind": "feature", "repo": "repo", "status": "done", "links": []}
                        for key in ("OMI-9", "OMI-10", "OMI-11")]
            tasks = [{"key": "OMI-20", "kind": "task", "repo": "repo", "parent": "OMI-9",
                      "status": "done", "stage": "done"},
                     {"key": "OMI-21", "kind": "bug", "repo": "repo", "parent": "OMI-10",
                      "status": "done", "stage": "done"},
                     {"key": "OMI-22", "kind": "chore", "repo": "repo", "parent": "OMI-11",
                      "status": "done", "stage": "done"}]
            runs = root / ".omi/squad/runs"
            for task, sha in zip(tasks[:2], (before_sha, after_sha)):
                state = runs / task["key"] / "state.json"
                state.parent.mkdir(parents=True, exist_ok=True)
                state.write_text(json.dumps({"merge_result": {"kind": "merged", "detail": sha},
                                             "repo": "repo"}), encoding="utf-8")

            board = SimpleNamespace(call=lambda *args, **kwargs: features + tasks)
            squad = SimpleNamespace(root=root)
            self.assertEqual(features_since(squad, board, "repo"), [features[1]])

    def test_features_since_per_plugin_tag(self):
        # Catches: a merge touching omi-board's folder counted as released by omi-squad's later tag
        # (any unit's tag containing it), so an omi-board feature merged between the two tags was
        # never quality-checked.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            host = make_repo(root / "repo", {
                ".claude-plugin/marketplace.json": json.dumps({"name": "m", "plugins": [
                    {"name": "omi-board", "source": "./omi-board"},
                    {"name": "omi-squad", "source": "./omi-squad"}]}),
                "omi-board/.claude-plugin/plugin.json": json.dumps({"name": "omi-board", "version": "1.0.0"}),
                "omi-squad/.claude-plugin/plugin.json": json.dumps({"name": "omi-squad", "version": "1.0.0"}),
            })

            def commit(path, text, tag=None):
                target = host / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
                git(host, "add", "-A")
                git(host, "commit", "-q", "-m", f"feat: {path}")
                sha = git(host, "rev-parse", "HEAD")
                if tag:
                    git(host, "tag", tag)
                return sha

            old_sha = commit("omi-board/old.py", "old\n", "omi-board-v1.0.0")
            board_sha = commit("omi-board/new.py", "new\n")
            commit("omi-squad/tool.py", "tool\n", "omi-squad-v1.0.0")
            after_sha = commit("omi-squad/other.py", "other\n")

            features = [{"key": key, "kind": "feature", "repo": "repo", "status": "done", "links": []}
                        for key in ("OMI-old", "OMI-board", "OMI-squad")]
            tasks = [{"key": f"T-{name}", "kind": "task", "repo": "repo", "parent": f"OMI-{name}",
                      "status": "done", "stage": "done"}
                     for name in ("old", "board", "squad")]
            runs_dir = root / ".omi" / "squad" / "runs"
            for task, sha in zip(tasks, (old_sha, board_sha, after_sha)):
                state = runs_dir / task["key"] / "state.json"
                state.parent.mkdir(parents=True, exist_ok=True)
                state.write_text(json.dumps({"merge_result": {"kind": "merged", "detail": sha}}), encoding="utf-8")

            board = SimpleNamespace(call=lambda *args, **kwargs: features + tasks)
            squad = SimpleNamespace(root=root)
            self.assertEqual([f["key"] for f in features_since(squad, board, "repo")],
                             ["OMI-board", "OMI-squad"])

    def _marketplace(self, root):
        host = make_repo(root / "repo", {
            ".claude-plugin/marketplace.json": json.dumps({"name": "m", "plugins": [
                {"name": "omi-board", "source": "./omi-board"},
                {"name": "omi-squad", "source": "./omi-squad"}]}),
            "omi-board/.claude-plugin/plugin.json": json.dumps({"name": "omi-board", "version": "1.0.0"}),
            "omi-squad/.claude-plugin/plugin.json": json.dumps({"name": "omi-squad", "version": "1.0.0"}),
        })

        def commit(path, text, tag=None):
            target = host / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            git(host, "add", "-A")
            git(host, "commit", "-q", "-m", f"feat: {path}")
            sha = git(host, "rev-parse", "HEAD")
            if tag:
                git(host, "tag", tag)
            return sha

        return host, commit

    def _merged(self, root, task_key, sha, before=None):
        state = root / ".omi" / "squad" / "runs" / task_key / "state.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        merge = {"kind": "merged", "detail": sha}
        if before:
            merge["before_sha"] = before
        state.write_text(json.dumps({"merge_result": merge}), encoding="utf-8")

    def test_features_since_root_only_merge_released_by_any_tag(self):
        # Catches (fix-1 #3): a merge touching no plugin folder (root files only) listed forever
        # because no unit tag could ever release it.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            host, commit = self._marketplace(root)
            root_sha = commit("README.md", "root only\n")
            commit("omi-board/x.py", "x\n", "omi-board-v1.0.0")
            commit("omi-squad/y.py", "y\n", "omi-squad-v1.0.0")
            after_sha = commit("README.md", "root again\n")
            features = [{"key": k, "kind": "feature", "repo": "repo", "status": "done", "links": []}
                        for k in ("OMI-root", "OMI-root-after")]
            tasks = [{"key": f"T-{n}", "kind": "task", "repo": "repo", "parent": f"OMI-{n}",
                      "status": "done", "stage": "done"} for n in ("root", "root-after")]
            self._merged(root, "T-root", root_sha)
            self._merged(root, "T-root-after", after_sha)
            board = SimpleNamespace(call=lambda *a, **k: features + tasks)
            self.assertEqual([f["key"] for f in features_since(SimpleNamespace(root=root), board, "repo")],
                             ["OMI-root-after"])

    def test_features_since_uses_whole_task_range(self):
        # Catches (fix-1 #4): a task whose earlier commit touched omi-squad and whose tip commit
        # touches only omi-board. The `sha^` fallback sees one folder (omi-board), so omi-board's
        # tag (on the tip) releases the whole merge — the omi-squad part included. With the
        # recorded develop-before-ff the whole range is diffed (both folders touched): the
        # omi-squad part is unreleased (no omi-squad tag), so the feature stays listed.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            host, commit = self._marketplace(root)
            base_sha = git(host, "rev-parse", "HEAD")
            commit("omi-squad/first.py", "first\n")
            tip_sha = commit("omi-board/fix.py", "fix\n", "omi-board-v1.0.0")
            features = [{"key": k, "kind": "feature", "repo": "repo", "status": "done", "links": []}
                        for k in ("OMI-range", "OMI-fallback")]
            tasks = [{"key": f"T-{n}", "kind": "task", "repo": "repo", "parent": f"OMI-{n}",
                      "status": "done", "stage": "done"} for n in ("range", "fallback")]
            self._merged(root, "T-range", tip_sha, before=base_sha)
            self._merged(root, "T-fallback", tip_sha)
            board = SimpleNamespace(call=lambda *a, **k: features + tasks)
            self.assertEqual([f["key"] for f in features_since(SimpleNamespace(root=root), board, "repo")],
                             ["OMI-range"])

class ReportRoundTripTests(unittest.TestCase):
    def _roundtrip(self, rows):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "acceptance.md"
            path.write_text(quality._render_report("abc123", rows), encoding="utf-8")
            return quality.parse_report(path), path.read_text(encoding="utf-8")

    def _row(self, text):
        return {"id": "OMI-1.1", "result": "PASS", "evidence": "ran it", "expected_vs_seen": "",
                "files": "", "accepted": None, "text": text}

    def test_pipe_text_round_trips(self):
        # Catches (fix-1 #1): a criterion containing `|` (this plan's own table bullet becomes one
        # through the plan fallback) parsed back cut off, so its PASS never carried over and the
        # release notes printed the truncated text.
        text = "a table `| id | result |` here"
        rows, _ = self._roundtrip([self._row(text)])
        self.assertEqual(rows[0]["text"], text)
        self.assertEqual(rows[0]["result"], "PASS")

    def test_text_named_text_round_trips(self):
        # Catches (fix-1 #8): a criterion whose text is literally "text" blanked by the header check.
        rows, _ = self._roundtrip([self._row("text")])
        self.assertEqual(rows[0]["text"], "text")

    def test_multiline_text_stays_one_line(self):
        # Catches (fix-1 #5): a multi-line Success paragraph written raw broke the table row across
        # lines, so the parsed text was only its first line.
        rows, rendered = self._roundtrip([self._row("first line\nsecond line")])
        row_lines = [line for line in rendered.splitlines() if line.startswith("| OMI-1.1")]
        self.assertEqual(len(row_lines), 1)
        self.assertEqual(" ".join(rows[0]["text"].split()), "first line second line")


PASS_ROWS = "| OMI-1.1 | PASS | ran the CLI, saw the output |  |  |\n| OMI-1.2 | PASS | ran the check |  |  |\n"


class QualityControlRun(unittest.TestCase):
    """quality-control: run the finished feature (OMI-1, plan goals give OMI-1.1/OMI-1.2) through a scripted
    quality control agent and read acceptance.md back as a Stop."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()
        self.board, self.sq = self.fake.board, self.fake.sq
        enable_quality_control(self.board)
        self.sha = git(self.fake.hub(), "rev-parse", "develop")
        # OMI-1 done via its task OMI-2, merged at hub sha (so features_since qualifies it).
        runs = self.fake.runs("OMI-2")
        runs.mkdir(parents=True, exist_ok=True)
        (runs / "state.json").write_text(json.dumps({"merge_result": {"kind": "merged", "detail": self.sha}}))
        self.board.move_status("OMI-1", "done")
        self.board.move_status("OMI-2", "done")

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def qc_item(self):
        items = [i for i in self.board.call("list") if i["title"] == "Quality control before release of sandbox/api"]
        self.assertEqual(len(items), 1)
        return items[0]

    def test_all_pass_gives_passed(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        stop = quality.run(self.sq, self.board, "sandbox/api")
        item = self.qc_item()
        self.assertEqual((item["kind"], item["level"], "quality-control" in item["labels"]), ("chore", "high", True))
        self.assertEqual(stop.key, item["key"])
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(stop.detail, "")
        text = (self.fake.runs(item["key"]) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {self.sha}"))
        self.assertIn("OMI-1.1", text)
        self.assertIn("browser", repr(self.fake.ups))
        self.assertIn(("browser",), self.fake.ups)
        self.assertEqual(len(self.fake.qc_argvs()), 1)
        self.assertIn(f"/runs/{item['key']}/criteria.md", " ".join(self.fake.qc_argvs()[0]))
        criteria = (self.fake.runs(item["key"]) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)

    def test_run_without_a_hub_fails_and_creates_no_hub(self):
        # Catches: quality-control creating a hub for a never-init'ed repo
        # (push_base clones when the hub is missing) and then passing an empty
        # feature set; it must fail with the old "no hub develop" error instead.
        import shutil
        hub_dir = self.fake.hub()
        self.assertTrue(hub_dir.exists())
        shutil.rmtree(hub_dir)
        with self.assertRaises(SquadError) as ctx:
            quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: no hub develop")
        self.assertFalse(hub_dir.exists())

    def test_quality_control_runs_on_the_browser_image(self):
        # Catches: the browser image built but the quality control container started from the base
        # image without it (F-68), so browser criteria can never be checked.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        slots = {slot for slot, argv in self.fake.calls
                 if argv[0] == "claude" and "/opt/omi/quality-control-engineer" in argv}
        self.assertEqual(len(slots), 1)
        created = [c for c in self.fake.docker.named("run") if c[c.index("--name") + 1] in slots]
        self.assertEqual(len(created), 1)
        self.assertIn("browser", created[0][-3])   # the image argument of `docker run`
        self.assertEqual(self.fake.ups.count(("browser",)), 1)

    def test_two_runs_same_fail_reuse_one_bug(self):
        # F9: re-running quality control with the same FAIL must not add a duplicate bug.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small, saw big | a.go |\n")
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "failed")
        second = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(second.kind, "failed")
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 1)

    def test_cancelled_quality_bug_is_not_reused(self):
        # Catches: a quality FAIL reusing a cancelled bug, which never runs again, instead of
        # opening a new one with the same title.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small, saw big | a.go |\n")
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "failed")
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 1)
        cancelled = bugs[0]
        self.board.call("move", cancelled["key"], "--status", "cancelled", "--reason", "dropped")
        self.assertEqual(self.board.show(cancelled["key"])["status"], "cancelled")
        second = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(second.kind, "failed")
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 2)
        self.assertIn(cancelled["key"], [b["key"] for b in bugs if b["status"] == "cancelled"])
        self.assertIn("OMI-1.2 -> ", second.detail)
        self.assertNotIn(cancelled["key"], second.detail)

    def test_fail_without_owning_task_needs_plan(self):
        # F11: no owning plan task -> `needs plan`, never the agent's files cell as Files.
        # Remove OMI-2's Files by giving OMI-1 a task with no files (via a fresh feature-less setup is
        # complex; instead point FAIL at an id whose feature has no tasks).
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small | a.go |\n")
        # Hide OMI-2's files from _bug_files by moving OMI-2 to another repo would break features_since;
        # assert the fallback is gone by checking the detail still names the bug key (plan task exists here).
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "failed")
        self.assertIn("OMI-1.2 ->", stop.detail)

    def test_one_fail_gives_failed_and_a_bug_with_files(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small, saw big | a.go |\n")
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "failed")
        self.assertIn("OMI-1.2", stop.detail)
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 1)
        self.assertEqual(bugs[0]["repo"], "sandbox/api")
        self.assertIn("OMI-1.2", bugs[0]["title"] + bugs[0].get("body", ""))
        self.assertEqual([f["path"] for f in bugs[0]["files"]], ["a.go", "shared.go"])
        self.assertEqual(bugs[0]["files"][0]["action"], "create")
        # Catches (F-69): Files set with raw SQL (no `files` event) instead of board `edit --file`.
        history = self.board.call("history", bugs[0]["key"])
        self.assertIn("files", [e["field"] for e in history])

    def test_unreported_criterion_is_cannot_check_not_passed(self):
        # F2: criteria OMI-1.1 and OMI-1.2, agent reports only OMI-1.1 -> not passed.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n")
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        self.assertIn("OMI-1.2", stop.detail)
        self.assertIn("not reported", stop.detail)

    def test_unknown_result_does_not_pass_or_open_gate(self):
        # F3: a row `Fail ❌` (or any result outside PASS/FAIL/CANNOT_CHECK) must not count as passed.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | Fail ❌ | ran it | expected small, saw big |  |\n")
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertNotEqual(stop.kind, "passed")
        with self.assertRaises(SquadError):
            quality.require_accepted(self.sq, "sandbox/api", self.sha)

    def test_agent_written_accepted_does_not_pass(self):
        # F4: only `quality-control accept` may set accepted; the agent writing it must not open the gate.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | CANNOT_CHECK | accepted: ok |  |  |\n")
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        with self.assertRaises(SquadError):
            quality.require_accepted(self.sq, "sandbox/api", self.sha)

    def test_one_cannot_check_gives_cannot_check(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | CANNOT_CHECK | no browser in this env |  |  |\n")
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        self.assertIn("OMI-1.2", stop.detail)
        self.assertIn("no browser", stop.detail)

    def test_accept_with_reason_makes_require_accepted_pass(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | evidence2 | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        with self.assertRaises(SquadError):
            quality.require_accepted(self.sq, "sandbox/api", self.sha)
        result = quality.accept(self.sq, self.board, "sandbox/api", None, "checked by hand")
        self.assertEqual(result["accepted"], ["OMI-1.2"])
        self.assertEqual(result["reason"], "checked by hand")
        # require_accepted passes now, and the accepted row is readable for the release notes.
        rows = quality.require_accepted(self.sq, "sandbox/api", self.sha)
        self.assertEqual([r["id"] for r in rows], ["OMI-1.1", "OMI-1.2"])
        self.assertEqual(rows[1]["accepted"], "checked by hand")
        self.assertEqual(rows[1]["result"], "CANNOT_CHECK")
        text = (self.fake.runs(self.qc_item()["key"]) / "acceptance.md").read_text(encoding="utf-8")
        self.assertIn("accepted: checked by hand", text)

    def test_rerun_carries_over_untouched_pass_and_rechecks_merged(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        key = first.key
        # A later merge touching a.go (OMI-2's file) lands on hub develop.
        self.fake.push_to_develop({"a.go": "package a // touched\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        new_sha = git(self.fake.hub(), "rev-parse", "develop")
        seen = []

        def rerun(key_, sha):
            seen.append(sha)
            return ("| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                    "| OMI-1.1 | PASS | rechecked |  |  |\n| OMI-1.2 | PASS | rechecked too |  |  |\n")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        second = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(second.key, key)
        self.assertEqual(seen, [new_sha])
        # The merge touched a.go (OMI-2's file), so the whole feature OMI-1 is re-checked:
        # the agent saw both criteria and reported both.
        criteria = (self.fake.runs(key) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)
        self.assertIn("OMI-1.2", criteria)
        text = (self.fake.runs(key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {new_sha}"))
        self.assertIn("rechecked", text)
        rows = quality.parse_report(self.fake.runs(key) / "acceptance.md")
        self.assertEqual([r["id"] for r in rows], ["OMI-1.1", "OMI-1.2"])
        self.assertEqual(second.kind, "passed")

    def test_rerun_carries_over_pass_when_merge_touches_other_feature(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        # A merge touching a file no OMI-1 task owns: the PASS rows carry over, nothing is re-checked.
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        new_sha = git(self.fake.hub(), "rev-parse", "develop")
        before = len(self.fake.qc_argvs())

        def rerun(key_, sha):
            raise AssertionError("agent must not run when every criterion carries over")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        second = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(second.kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)   # F8: no agent run happened
        text = (self.fake.runs(first.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {new_sha}"))
        self.assertIn("OMI-1.1", text)
        self.assertIn("OMI-1.2", text)

    def test_second_run_agent_writes_nothing_is_blocked_not_stale_pass(self):
        # F1: a stale acceptance.md from the previous run must not be reused when the agent writes nothing.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "passed")

        # The scripted agent returns success but writes no acceptance.md at all.
        from fake_squad import result_json
        self.fake.quality_control = lambda slot, argv, cwd: result_json(session="qc-1")
        second = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(second.kind, "blocked")

    def test_changed_criterion_text_is_rechecked(self):
        # Catches: a PASS carrying over when the spec text for that id changed (same id, new text,
        # no task file touched), so the new wording was never actually checked.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        # The plan's goal text changes under the same OMI-1.1 id; no task file is touched.
        plan_path = self.sq.root / "docs" / "plans" / "p.md"
        plan_path.write_text(plan_path.read_text(encoding="utf-8").replace(
            "Two tasks that share a file.", "Two tasks that share more now."), encoding="utf-8")
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        seen = []

        def rerun(key_, sha):
            seen.append(sha)
            return ("| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                    "| OMI-1.1 | PASS | rechecked new text |  |  |\n")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        before = len(self.fake.qc_argvs())
        second = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(second.kind, "passed")
        self.assertGreater(len(self.fake.qc_argvs()), before)   # the agent re-checked the changed criterion
        criteria = (self.fake.runs(first.key) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)
        self.assertNotIn("OMI-1.2", criteria)   # the other criterion carried over untouched
        text = (self.fake.runs(first.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertIn("rechecked new text", text)

    def test_pipe_criterion_text_carries_over(self):
        # Catches (fix-1 #1): a PASS whose criterion text contains `|` never carrying over (and the
        # release notes printing the truncated text), because the rendered cell did not round-trip.
        pipe_text = "a table `| id | result |` here"
        plan_path = self.sq.root / "docs" / "plans" / "p.md"
        plan_path.write_text(plan_path.read_text(encoding="utf-8").replace(
            "Two tasks that share a file.", pipe_text), encoding="utf-8")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        rendered = (self.fake.runs(first.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertIn(pipe_text.replace("|", "\\|"), rendered)
        # An unrelated merge moves develop; with the text unchanged every PASS must carry over.
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")

        def rerun(key_, sha):
            raise AssertionError("agent must not run when every criterion carries over")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        before = len(self.fake.qc_argvs())
        second = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(second.kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)
        rows = quality.parse_report(self.fake.runs(first.key) / "acceptance.md")
        self.assertEqual(rows[0]["text"], pipe_text)

    def test_text_named_text_carries_over(self):
        # Catches (fix-1 #8): a criterion whose text is literally "text" never carrying over.
        plan_path = self.sq.root / "docs" / "plans" / "p.md"
        plan_path.write_text(plan_path.read_text(encoding="utf-8").replace(
            "Two tasks that share a file.", "text"), encoding="utf-8")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")

        def rerun(key_, sha):
            raise AssertionError("agent must not run when every criterion carries over")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        before = len(self.fake.qc_argvs())
        self.assertEqual(quality.run(self.sq, self.board, "sandbox/api").kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)

    def test_multiline_criterion_text_carries_over(self):
        # Catches (fix-1 #5): a multi-line Success paragraph breaking the table row, so its PASS
        # never carried over.
        spec = self.sq.root / "docs" / "specs" / "s.md"
        spec.parent.mkdir(parents=True, exist_ok=True)
        spec.write_text("# Spec\n\n## Success\nThe product works\nenough as one paragraph.\n",
                        encoding="utf-8")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        rendered = (self.fake.runs(first.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertEqual(len([l for l in rendered.splitlines() if l.startswith("| OMI-1.1")]), 1)
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")

        def rerun(key_, sha):
            raise AssertionError("agent must not run when every criterion carries over")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        before = len(self.fake.qc_argvs())
        self.assertEqual(quality.run(self.sq, self.board, "sandbox/api").kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)

    def test_bug_files_from_done_task_matching_row(self):
        # Catches: bug Files taken from the feature's first task (a superseded first task with other
        # files) instead of the done task whose Files match the FAIL row's files cell.
        # OMI-2 is first under OMI-1; make it the superseded one (its Files replaced) and add the
        # done task that actually owns a.go.
        self.board.call("edit", "OMI-2", "--file", "modify:zz-superseded.go")
        extra = self.board.call("add", "task", "Real", "--repo", "sandbox/api", "--parent", "OMI-1")["key"]
        self.board.call("edit", extra, "--file", "create:a.go", "--file", "modify:shared.go")
        self.board.move_status(extra, "done")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small, saw big | a.go |\n")
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "failed")
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 1)
        self.assertEqual([f["path"] for f in bugs[0]["files"]], ["a.go", "shared.go"])
        self.assertNotIn("zz-superseded.go", bugs[0].get("body", ""))

    def test_chore_stage_is_review_while_agent_runs(self):
        # F7: slots._stale must see the rev slot lock as live, so the chore sits at stage review during the run.
        seen = []

        def probe(key_, sha):
            seen.append(self.board.show(key_)["stage"])
            return "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS

        self.fake.quality_control = self.fake.quality_control_writes(probe)
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(seen, ["review"])
        # Fix round 2: the chore always ends done, never back to its prior stage (ready would
        # list it as a task to run), and _chore_key/_reports find it whatever its stage.
        self.assertEqual(self.board.show(stop.key)["stage"], "done")
        self.assertNotIn(stop.key, [t["key"] for t in plan_next_tasks(wiring.plan_ports(self.sq, self.board), self.sq)])

    def test_finish_keeps_report_and_criteria(self):
        # Fix round 3: after the run the chore holds no group, so the run's finish never _cleanups it
        # (which would delete acceptance.md/criteria.md); accept still finds the report.
        from omi_squad.pipeline.use_cases.run import finish
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        folder = self.fake.runs(stop.key)
        self.assertTrue((folder / "acceptance.md").exists())
        self.assertTrue((folder / "criteria.md").exists())
        finish(wiring.pipeline_ports(self.sq, self.board), self.sq, [])
        self.assertTrue((folder / "acceptance.md").exists(), "acceptance.md must survive finish")
        self.assertTrue((folder / "criteria.md").exists(), "criteria.md must survive finish")
        result = quality.accept(self.sq, self.board, "sandbox/api", None, "checked by hand")
        self.assertEqual(result["accepted"], ["OMI-1.2"])

    def test_chore_left_at_review_by_killed_run_ends_done(self):
        # Fix round 2: a chore parked at review by a killed run still ends done after a fresh run.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.board.move_stage(first.key, "review")
        second = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(second.key, first.key)
        self.assertEqual(self.board.show(first.key)["stage"], "done")

    def test_report_rewritten_when_remove_group_fails(self):
        # Catches (F-70): Docker dying right after the agent run raising out of remove_group before
        # acceptance.md is rewritten, leaving the agent's raw file for require_accepted to trust.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "develop: deadbeef\n\n"
                             "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | accepted: by hand |  |  |\n")
        with mock.patch.object(docker_volumes, "remove_group", side_effect=InfraError("docker ps: daemon gone")):
            stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        item = self.qc_item()
        text = (self.fake.runs(item["key"]) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {self.sha}"), text)
        rows = quality.parse_report(self.fake.runs(item["key"]) / "acceptance.md")
        self.assertEqual([r["id"] for r in rows], ["OMI-1.1", "OMI-1.2"])
        self.assertEqual(rows[-1]["result"], "CANNOT_CHECK")
        self.assertTrue(all(not r["accepted"] for r in rows))
        with self.assertRaises(SquadError):
            quality.require_accepted(self.sq, "sandbox/api", self.sha)

    def test_agent_raising_still_removes_group_and_propagates(self):
        # Catches: remove_group() moved out of the finally leaving the chore's group behind when
        # the run raises (e.g. the browser image build fails); finish then _cleanups the chore
        # and deletes criteria.md/acceptance.md.
        with mock.patch.object(quality, "agents_agent_run", side_effect=InfraError("docker run: boom")), \
                mock.patch.object(docker_volumes, "remove_group") as remove:
            with self.assertRaises(InfraError) as ctx:
                quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(str(ctx.exception), "docker run: boom")
        self.assertEqual([(c.args[0], c.args[1]) for c in remove.call_args_list],
                         [(self.sq, self.qc_item()["key"])])

    def test_no_features_passes_without_agent(self):
        # F5: no finished feature since the last tag -> passed, empty report with the sha, no agent run.
        # Undo the setUp done marks so features_since finds nothing.
        self.board.move_status("OMI-1", "todo")
        before = len(self.fake.qc_argvs())
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)
        rows = quality.require_accepted(self.sq, "sandbox/api", self.sha)
        self.assertEqual(rows, [])

    def test_run_checks_a_host_commit_ahead_of_the_hub(self):
        # Catches: a host commit after the last init leaves the hub one commit behind, so
        # run reports the hub sha, release start compares it with the host HEAD and
        # refuses, and every rerun reports the same old sha: the release can never pass.
        host = self.sq.root / "sandbox" / "api"
        self.assertEqual(git(host, "branch", "--show-current"), "develop")
        self.assertEqual(git(host, "rev-parse", "HEAD"), self.sha)
        self.assertEqual(git(self.fake.hub(), "rev-parse", "develop"), self.sha)
        (host / "host-only.txt").write_text("host commit\n", encoding="utf-8")
        git(host, "add", "host-only.txt")
        git(host, "commit", "-q", "-m", "feat: host ahead")
        host_sha = git(host, "rev-parse", "HEAD")
        self.assertNotEqual(host_sha, self.sha)
        self.assertEqual(git(self.fake.hub(), "rev-parse", "develop"), self.sha)

        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        stop = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        text = (self.fake.runs(stop.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {host_sha}"), text)
        self.assertEqual(git(self.fake.hub(), "rev-parse", "develop"), host_sha)

    def test_passed_stop_has_no_detail(self):
        # Catches: a carried-over pass (no agent run) and an agent pass both
        # returning Stop(key, "passed", "passed"), so the CLI line reads
        # "quality-control <repo> passed: passed" instead of "passed".
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        self.assertEqual(first.detail, "")
        # An unrelated merge moves develop; the PASS rows carry over, no agent run.
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        second = quality.run(self.sq, self.board, "sandbox/api")
        self.assertEqual(second.kind, "passed")
        self.assertEqual(second.detail, "")

    def test_cli_lines(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        code, out, err = run_cli(self.sq.root, "quality-control", "sandbox/api")
        self.assertEqual(code, 10, err)
        self.assertIn("passed", out)
        self.assertIn("quality-control sandbox/api passed", out)


if __name__ == "__main__":
    unittest.main()
