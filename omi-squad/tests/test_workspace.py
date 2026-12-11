"""setup (main role file, skill deny list, no squad section) and status (items, costs, Docker, kept work)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_squad import FakeSquad
from helpers import PLUGIN, make_root, run_cli
from omi_squad import workspace
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.domain.errors import InfraError

SKILLS = PLUGIN.parent / "omi-skills"


class Setup(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1, "skills": {"apps": [], "mode": "block"}})
        self._env = mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(SKILLS)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def settings(self):
        return json.loads((self.root / ".claude" / "settings.json").read_text(encoding="utf-8"))

    def test_setup_fresh(self):
        changed = workspace.setup(self.root)
        self.assertIn(".claude/AGENTS.md created", changed)
        agents = (self.root / ".claude" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(agents, (PLUGIN / "templates" / "main" / "AGENTS.md").read_text(encoding="utf-8"))
        deny = self.settings()["permissions"]["deny"]
        self.assertEqual(sorted(deny), sorted(f"Skill({s})" for s in workspace.MAIN_DENY))
        setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        self.assertNotIn("squad", setting)   # squad settings live on omi-board; a section would fail every command
        self.assertEqual(setting["skills"], {"apps": [], "mode": "block"})

    def test_setup_idempotent_and_never_overwrites(self):
        # Catches: setup clobbering the user's role file, squad section, other settings, or duplicating rules.
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "AGENTS.md").write_text("my own role\n", encoding="utf-8")
        (self.root / ".claude" / "settings.json").write_text(json.dumps(
            {"permissions": {"allow": ["Bash(git push:*)"], "deny": ["Skill(omi-skills:execute)"]},
             "enabledPlugins": {"omi-skills@omi-framework": True}}), encoding="utf-8")
        setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        setting["squad"] = {"maxParallel": 3}
        (self.root / ".omi" / "omi-setting.json").write_text(json.dumps(setting), encoding="utf-8")
        workspace.setup(self.root)
        self.assertEqual(workspace.setup(self.root), [])
        self.assertEqual((self.root / ".claude" / "AGENTS.md").read_text(encoding="utf-8"), "my own role\n")
        settings = self.settings()
        self.assertEqual(len(settings["permissions"]["deny"]), len(workspace.MAIN_DENY))
        self.assertEqual(settings["permissions"]["allow"], ["Bash(git push:*)"])
        self.assertTrue(settings["enabledPlugins"]["omi-skills@omi-framework"])
        setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        self.assertEqual(setting["squad"], {"maxParallel": 3})

    def test_main_keeps_its_skills(self):
        kept = {"brainstorm", "plan", "review-feedback", "ui-design", "setup", "brief"}
        denied = {s.split(":")[1] for s in workspace.MAIN_DENY}
        self.assertIn("quality-control", denied)
        self.assertEqual(kept & denied, set())
        self.assertEqual(kept | denied, {p.name for p in (SKILLS / "skills").iterdir() if p.is_dir()})


class Status(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def test_status_totals(self):
        board, sq = self.fake.board, self.fake.sq
        board.agent_run("OMI-2", slot="eng-1", input_tokens=10, output_tokens=5, cost=0.5)
        board.agent_run("OMI-2", slot="eng-1", input_tokens=1, output_tokens=1, cost=0.25)
        board.agent_run("OMI-3", slot="eng-2", input_tokens=100, output_tokens=50, cost=1.0)
        with mock.patch.object(docker_cli, "ensure_daemon", side_effect=InfraError(docker_cli.DAEMON_DOWN)):
            data = workspace.status(sq, board)
        items = {i["key"]: i for i in data["items"]}
        self.assertEqual(sorted(items), ["OMI-2", "OMI-3"])
        self.assertEqual((items["OMI-2"]["cost_usd"], items["OMI-2"]["input_tokens"]), (0.75, 11))
        self.assertEqual(items["OMI-2"]["attempts"], 0)
        self.assertEqual(data["totals"]["cost_usd"], 1.75)
        self.assertIsNone(data["docker"])
        self.assertEqual(data["kept"], [])

    def test_status_counts_only_task_kinds(self):
        # Catches: epic, nfr and change items with a stage counted as tasks (not the one list pipeline uses).
        board, sq = self.fake.board, self.fake.sq
        task = board.call("add", "task", "T", "--repo", "sandbox/api")["key"]
        board.move_stage(task, "running")
        others = []
        for kind in ("epic", "nfr", "change"):
            key = board.call("add", kind, kind.title(), "--repo", "sandbox/api")["key"]
            board.move_stage(key, "running")
            others.append(key)
        with mock.patch.object(docker_cli, "ensure_daemon", side_effect=InfraError(docker_cli.DAEMON_DOWN)):
            data = workspace.status(sq, board)
        keys = {i["key"] for i in data["items"]}
        self.assertIn(task, keys)
        self.assertFalse(keys & set(others), keys)

    def test_status_adds_up_skills_per_item(self):
        # Catches: skills summed outside status (a second agent-run list, spliced by line index: F-23).
        board, sq = self.fake.board, self.fake.sq
        board.agent_run("OMI-2", slot="eng-1", skills=json.dumps({"omi-skills:execute": 1}))
        board.agent_run("OMI-2", slot="eng-1", skills=json.dumps({"omi-skills:execute": 2, "omi-skills:debug": 1}))
        board.agent_run("OMI-3", slot="eng-2")
        with mock.patch.object(docker_cli, "ensure_daemon", side_effect=InfraError(docker_cli.DAEMON_DOWN)):
            data = workspace.status(sq, board)
        items = {i["key"]: i for i in data["items"]}
        self.assertEqual(items["OMI-2"]["skills"], {"omi-skills:execute": 3, "omi-skills:debug": 1})
        self.assertEqual(items["OMI-3"]["skills"], {})
        lines = workspace.status_text(data).splitlines()
        self.assertRegex(next(x for x in lines if x.startswith("OMI-2")), r"skills execute×3 debug×1$")
        self.assertNotIn("skills", next(x for x in lines if x.startswith("OMI-3")))

    def test_status_text_aligns_waiting_rows(self):
        # Catches: a waiting (needs_decision) stage pushing its row's assignee column right of the others (F-24).
        row = dict(status="open", assignee="eng-1", attempts=1, input_tokens=1, output_tokens=1, cost_usd=0, skills={})
        data = {"items": [dict(row, key="OMI-2", stage="waiting", last_stop="needs_decision"),
                          dict(row, key="OMI-3", stage="running", last_stop=None)],
                "totals": dict(runs=0, input_tokens=0, output_tokens=0, cache_read_tokens=0, cost_usd=0),
                "docker": None, "kept": []}
        lines = workspace.status_text(data).splitlines()
        self.assertEqual(lines[0].index("eng-1"), lines[1].index("eng-1"))

    def test_kept_blocked_branch(self):
        board, sq = self.fake.board, self.fake.sq
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n"}, status="BLOCKED", question="no db")
        from omi_squad.agents.use_cases.dispatch import dispatch
        from omi_squad.entry import wiring
        dispatch(wiring.agents_ports(sq, board), sq, "OMI-2", "engineer", None, None)
        with mock.patch.object(DockerContainers, "resources", return_value={"containers": 4, "volumes": 2, "image_bytes": 9}):
            data = workspace.status(sq, board)
        self.assertEqual(data["kept"], [{"key": "OMI-2", "reason": "blocked: branch task/OMI-2 and its session kept"}])
        self.assertEqual(data["docker"], {"containers": 4, "volumes": 2, "image_bytes": 9})
        code, out, err = run_cli(sq.root, "status")
        self.assertEqual(code, 0, err)
        self.assertIn("OMI-2", out)
        self.assertIn("total", out)


if __name__ == "__main__":
    unittest.main()
