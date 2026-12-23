"""rescue with fake ports: the work a killed command left is pushed from a stopped agent's container, its run recorded."""
import json
import unittest
from pathlib import PurePosixPath

from fake_ports import FakeBoard, FakeContainers, FakeFiles, FakeJobs, fake_ports
from omi_squad.agents.use_cases.collect import collect
from omi_squad.agents.use_cases.rescue import rescue
from omi_squad.shared.domain.errors import InfraError
from omi_squad.shared.domain.squad import Squad

META = {"profile": "eng-a", "level": "medium", "harness": "claudecode", "model": "m", "effort": "low", "account": "A",
        "run_id": 7, "slot": "engineer", "role": "engineer"}
PUSHED = {"pushed": True, "head_sha": "h", "committed_leftovers": False, "files": ["a.go"]}


class Rescue(unittest.TestCase):
    def setUp(self):
        self.sq = Squad(root=PurePosixPath("ws"), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="x")

    def ports(self, runs=None, work=("eng-a", "eng-b"), result=PUSHED):
        """Ports whose container and job calls land in `self.seen`, in order; `result` may be an exception."""
        self.seen = seen = []
        self.files = FakeFiles(runs={"OMI-2": dict(runs or {})})
        self.board = FakeBoard()

        class Containers(FakeContainers):
            def start(self, name):
                seen.append(("start", name))

            def stop(self, name):
                seen.append(("stop", name))

        class Jobs(FakeJobs):
            def job(self, name, job_name, *args):
                seen.append(("job", name, job_name, args))
                if isinstance(result, Exception):
                    raise result
                return dict(result)
        return fake_ports(board=self.board, containers=Containers(work=work), jobs=Jobs(), files=self.files)

    def test_every_work_container_is_stopped_before_the_job(self):
        # Catches: the push taking files an agent in another container of the task is still writing.
        rescue(self.ports(), self.sq, "OMI-2")
        self.assertEqual(self.seen, [
            ("stop", "eng-a"), ("stop", "eng-b"), ("start", "eng-a"),
            ("job", "eng-a", "slot_job", ("rescue", "--repo", "/ws/sandbox/api", "--branch", "task/OMI-2",
                                          "--base", "develop", "--message", "chore: leftovers of OMI-2")),
            ("stop", "eng-a")])
        self.assertEqual(json.loads(self.files.read("OMI-2", "finish.json")), PUSHED)

    def test_the_killed_run_is_recorded_as_timed_out(self):
        # Catches: the killed run's row left at `running`, or its report never read.
        p = self.ports({"running.json": json.dumps(META), "run-1.json": "{}", "report.md": "Status: DONE\n"})
        rescue(p, self.sq, "OMI-2")
        self.assertEqual(json.loads(self.files.read("OMI-2", "run-2.json")),
                         {"meta": META, "stdout": "", "timed_out": True})
        self.assertFalse(self.files.exists("OMI-2", "running.json"))
        self.files.remove("OMI-2", "run-1.json")
        self.assertEqual(collect(p, "OMI-2").kind, "ok")
        self.assertEqual([(r["run"], r["outcome"]) for r in self.board.run_rows], [(7, "error")])

    def test_nothing_pushed_still_records_the_run(self):
        # Catches: finish.json of an earlier push replaced by an empty one, or the record tied to the push.
        rescue(self.ports({"running.json": json.dumps(META), "finish.json": "old"}, result={"pushed": False}),
               self.sq, "OMI-2")
        self.assertEqual(self.files.read("OMI-2", "finish.json"), "old")
        self.assertTrue(self.files.exists("OMI-2", "run-1.json"))

    def test_no_running_file_writes_no_record(self):
        rescue(self.ports(), self.sq, "OMI-2")
        self.assertEqual(self.files.names("OMI-2", "run-*.json"), [])

    def test_a_reviewers_running_file_writes_no_record(self):
        # Catches: a killed reviewer's run read as the engineer's hung run.
        rescue(self.ports({"running.json": json.dumps({**META, "role": "reviewer"})}), self.sq, "OMI-2")
        self.assertEqual(self.files.names("OMI-2", "run-*.json"), [])

    def test_without_a_container_one_is_created_on_the_work_volume(self):
        # Catches: "no container" read as "no work", though an image rebuild removes containers and keeps the volume.
        p = self.ports({"running.json": json.dumps(META)}, work=())
        rescue(p, self.sq, "OMI-2")
        (owner, _, _, work, _, _, name), = p.containers.ensured
        self.assertEqual((owner, work), ("OMI-2", True))
        self.assertEqual([(call[0], call[1]) for call in self.seen],
                         [("stop", name), ("start", name), ("job", name), ("stop", name)])
        self.assertTrue(self.files.exists("OMI-2", "run-1.json"))

    def test_a_failed_job_stops_the_container_and_keeps_running_json(self):
        # Catches: a failed push closing the run, so the next recovery no longer knows it.
        with self.assertRaises(InfraError):
            rescue(self.ports({"running.json": json.dumps(META)}, result=InfraError("push refused")), self.sq, "OMI-2")
        self.assertEqual(self.seen[-1], ("stop", "eng-a"))
        self.assertEqual(list(self.files.runs["OMI-2"]), ["running.json"])


if __name__ == "__main__":
    unittest.main()
