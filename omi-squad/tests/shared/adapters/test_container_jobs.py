"""Container jobs: "/opt/omi/jobs/<job>.py" in a container (JSON out, InfraError on failure) and slot preparation."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from fake_squad import FakeSquad
from omi_squad.shared.adapters.container_jobs import ContainerJobs
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.domain.errors import InfraError
from omi_squad.shared.domain.squad import Squad


class StubContainers:
    """exec_ returns one fixed result and records the calls."""

    def __init__(self, result):
        self.result, self.calls = result, []

    def exec_(self, name, argv, **kwargs):
        self.calls.append((name, argv, kwargs))
        return self.result


SQ = Squad(root=Path("/w"), base_branch="develop", max_parallel=1, max_attempts=3,
           gate_slots=1, profiles={}, apps=[], label="x")


class Job(unittest.TestCase):
    def test_job_returns_parsed_json(self):
        stub = StubContainers(subprocess.CompletedProcess([], 0, '{"ok": true}', ""))
        jobs = ContainerJobs(SQ, stub)
        self.assertEqual(jobs.job("c-1", "gate_job", "scope"), {"ok": True})
        name, argv, kwargs = stub.calls[0]
        self.assertEqual((name, argv), ("c-1", ["python3", "/opt/omi/jobs/gate_job.py", "scope"]))
        self.assertEqual(kwargs, {"check": False})

    def test_job_error_carries_the_jobs_last_stderr_line(self):
        stub = StubContainers(subprocess.CompletedProcess([], 1, "not json", "first\nlast line\n"))
        with self.assertRaisesRegex(InfraError, "^gate_job scope in c-1: last line$"):
            ContainerJobs(SQ, stub).job("c-1", "gate_job", "scope")

    def test_job_error_without_output_says_no_output(self):
        stub = StubContainers(subprocess.CompletedProcess([], 1, "", ""))
        with self.assertRaisesRegex(InfraError, "no output"):
            ContainerJobs(SQ, stub).job("c-1", "gate_job", "scope")


class KeepWorkArgv(unittest.TestCase):
    def _argv(self, keep_work):
        stub = StubContainers(subprocess.CompletedProcess([], 0, '{"branch": "task/OMI-2"}', ""))
        root = Path(tempfile.mkdtemp()) / "ws"
        root.mkdir(parents=True)
        sq = Squad(root=root, base_branch="develop", max_parallel=1, max_attempts=3,
                   gate_slots=1, profiles={}, apps=[], label="x")
        ContainerJobs(sq, stub).prepare_slot("eng-1", "sandbox/api", "OMI-2", keep_work=keep_work)
        return stub.calls[0][1]

    def test_keep_work_adds_the_flag_and_the_leftovers_message(self):
        # Catches: an engineer rerun resetting its branch over unpushed work that never reached the hub.
        self.assertEqual(self._argv(True),
                         ["python3", "/opt/omi/jobs/slot_job.py", "prepare", "--repo", "/ws/sandbox/api",
                          "--hub", "/hub/sandbox--api.git", "--branch", "task/OMI-2", "--base", "develop",
                          "--keep-work", "--message", "chore: leftovers of OMI-2"])

    def test_without_keep_work_the_argv_is_unchanged(self):
        # Catches: the gate, merge and reviewer slots suddenly rescuing work that is not theirs.
        argv = self._argv(False)
        self.assertNotIn("--keep-work", argv)
        self.assertNotIn("--message", argv)


class PrepareSlot(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()
        self.sq = self.fake.sq

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def test_slot_config_keeps_only_apps_of_the_repo(self):
        path = self.sq.root / ".omi" / "omi-setting.json"
        setting = json.loads(path.read_text(encoding="utf-8"))
        setting["skills"]["apps"].append({"path": "sandbox/api/sub", "stack": "python"})
        setting["skills"]["apps"].append({"path": "sandbox/api-x", "stack": "python"})
        setting["skills"]["other"] = 1
        path.write_text(json.dumps(setting), encoding="utf-8")
        ContainerJobs(self.sq, DockerContainers(self.sq)).prepare_slot("eng-1", "sandbox/api", "OMI-2")
        copy = json.loads((self.fake.slot_dir("eng-1") / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        self.assertEqual([a["path"] for a in copy["skills"]["apps"]], ["sandbox/api", "sandbox/api/sub"])
        self.assertEqual(copy["skills"]["other"], 1)
        self.assertEqual(copy["version"], 1)


if __name__ == "__main__":
    unittest.main()
