"""The release suite runs in the `release` group's gate container, removed when the release step ends."""
import tempfile
import unittest
from pathlib import Path

from helpers import git, write_acceptance
from omi_squad.entry import wiring
from omi_squad.release.use_cases.full_suite import full_suite
from omi_squad.release.use_cases.start import start
from omi_squad.shared.adapters.docker import volumes as docker_volumes
from omi_squad.shared.domain.errors import SquadError


class ReleaseGroup(unittest.TestCase):
    """The release suite runs in the `release` group's gate container, removed when the release step ends."""

    def setUp(self):
        from fake_squad import FakeSquad
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()
        key = self.fake.board.call("add", "chore", "Quality control before release of sandbox/api",
                                   "--repo", "sandbox/api", "--level", "high")["key"]
        self.fake.board.call("label", key, "quality-control")
        write_acceptance(self.fake.sq.root, key, git(self.fake.hub(), "rev-parse", "develop"),
                         [("OMI-1.1", "PASS", "ran it", "", "")])

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def test_full_suite_uses_release_group_and_removes_it(self):
        # Catches: the suite exec'ing in a task's or slot container, or the release container left behind.
        self.fake.verify_plan.write_text("1")   # the suite fails: start stops before any push
        with self.assertRaises(SquadError) as ctx:
            start(wiring.release_ports(self.fake.sq, self.fake.board), self.fake.sq, "sandbox/api")
        self.assertIn("full suite failed", str(ctx.exception))
        names = {name for name, _ in self.fake.calls}
        self.assertEqual(names, {self.fake.cname("release-ws-gate")})
        rms = self.fake.docker.named("rm")
        self.assertEqual(rms, [["docker", "rm", "-f", self.fake.cname("release-ws-gate")]])
        self.assertTrue(any("label=omi.task=release" in c for c in self.fake.docker.named("ps")))
        self.assertEqual(self.fake.docker.running, set())

    def test_start_clears_a_stale_release_group_first(self):
        # Catches: a release killed before its finally leaving its gate container, or its volume, to the next release.
        self.fake.verify_plan.write_text("1")   # the suite fails: start stops before any push
        with self.assertRaises(SquadError):
            start(wiring.release_ports(self.fake.sq, self.fake.board), self.fake.sq, "sandbox/api")
        calls = self.fake.docker.calls
        volume = ["docker", "volume", "rm", docker_volumes.work_volume(self.fake.sq, "release")]
        first_clear = calls.index(volume)
        first_gate = next(i for i, c in enumerate(calls) if c[1] == "run" and "--name" in c)
        self.assertLess(first_clear, first_gate)

    def test_full_suite_uses_owner_group(self):
        # Catches: review-plan's suite sharing the release group and being killed by (or killing) a release.
        full_suite(wiring.release_ports(self.fake.sq, self.fake.board), self.fake.sq, "sandbox/api", owner="OMI-9")
        names = {name for name, _ in self.fake.calls}
        self.assertEqual(names, {self.fake.cname("omi-9-ws-gate")})
        self.fake.calls.clear()
        full_suite(wiring.release_ports(self.fake.sq, self.fake.board), self.fake.sq, "sandbox/api")
        self.assertEqual({name for name, _ in self.fake.calls}, {self.fake.cname("release-ws-gate")})

    def test_full_suite_logs_per_owner(self):
        # Catches: two suites (release and review-plan) overwriting one shared log.
        full_suite(wiring.release_ports(self.fake.sq, self.fake.board), self.fake.sq, "sandbox/api", owner="OMI-9")
        self.assertTrue(any("/runs/OMI-9-sandbox--api-1.log" in argv for _, argv in self.fake.calls))
        self.fake.calls.clear()
        full_suite(wiring.release_ports(self.fake.sq, self.fake.board), self.fake.sq, "sandbox/api")
        self.assertTrue(any("/runs/release-sandbox--api-1.log" in argv for _, argv in self.fake.calls))

    def test_full_suite_logs_one_per_command_and_names_failing_log(self):
        # Catches: two verify commands sharing one log, and a failure text that does not name the failing command's log.
        import dataclasses
        command = self.fake.sq.apps[0]["verify"][0]
        app = dict(self.fake.sq.apps[0], verify=[command, command])
        sq = dataclasses.replace(self.fake.sq, apps=[app])
        self.fake.verify_plan.write_text("1")   # the first command fails, the second passes
        ok, text = full_suite(wiring.release_ports(sq, self.fake.board), sq, "sandbox/api")
        self.assertFalse(ok)
        argvs = [argv for _, argv in self.fake.calls if "verify" in argv]
        self.assertTrue(any("/runs/release-sandbox--api-1.log" in a for a in argvs))
        self.assertTrue(any("/runs/release-sandbox--api-2.log" in a for a in argvs))
        self.assertIn("release-sandbox--api-1.log", text)
        self.assertNotIn("release-sandbox--api-2.log", text.split("\n")[1])

    def test_full_suite_runs_object_entries_by_command(self):
        # Catches: a dict entry passed to gate_job verify instead of its command.
        import dataclasses
        app = dict(self.fake.sq.apps[0], verify=[{"run": "echo one", "paths": ["a.go"]}, {"run": "echo two", "paths": ["web"]}, "echo three"])
        sq = dataclasses.replace(self.fake.sq, apps=[app])
        ok, text = full_suite(wiring.release_ports(sq, self.fake.board), sq, "sandbox/api")
        self.assertTrue(ok)
        self.assertEqual(text.splitlines(), ["echo one: ok", "echo two: ok", "echo three: ok"])


if __name__ == "__main__":
    unittest.main()
