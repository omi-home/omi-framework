"""The host's Docker around a quality control run: what is listed, and what of a throwaway workspace is removed."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import FakeDocker
from omi_squad.quality.adapters.host_docker import HostDocker
from omi_squad.quality.domain.docker_changes import Resource, changes
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker.host_access import docker_path
from omi_squad.shared.domain.errors import InfraError
from omi_squad.shared.domain.squad import Squad, label_of

LISTS = {"container": ("docker", "ps", "-a"), "volume": ("docker", "volume", "ls"),
         "image": ("docker", "image", "ls")}
REMOVALS = (["docker", "rm"], ["docker", "volume", "rm"], ["docker", "rmi"])


class HostDockerCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.sq = Squad(root=Path(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="own", quality_control_docker=True)
        self.scratch = Path(self._tmp.name) / ".omi" / "squad" / "qc-work" / "OMI-9"

    def workspace(self, rel):
        """A throwaway workspace in the scratch folder; returns the label its squad puts on what it makes."""
        folder = self.scratch / rel
        (folder / ".omi").mkdir(parents=True)
        return label_of(docker_path(folder))

    def labelled(self, kind, label):
        """The argv prefix that lists only `kind` with this workspace label."""
        return (*LISTS[kind], "--filter", f"label=omi.squad={label}")

    def use(self, answers):
        self.fake = FakeDocker(answers)
        patch = mock.patch.object(docker_cli, "run", self.fake)
        patch.start()
        self.addCleanup(patch.stop)
        return HostDocker(self.sq)

    def removals(self):
        return [c for c in self.fake.calls if c[:2] in REMOVALS or c[:3] in REMOVALS]


class Snapshot(HostDockerCase):
    def test_lists_everything_and_marks_this_workspace(self):
        # Catches: stopped containers left out, another squad's label taken for ours, or an untagged image
        # reported as `<none>:<none>`.
        found = self.use({
            self.labelled("image", "own"): (0, "i1 omi:1\n"),
            LISTS["container"]: (0, "c1 db\nc2 eng own\nc3 other 123\nc4  own\n"),
            LISTS["volume"]: (0, "data data\nwork work own\n"),
            LISTS["image"]: (0, "i1 omi:1\ni2 <none>:<none>\n")}).snapshot()
        self.assertEqual(found, {
            "container": {"c1": Resource("db", False), "c2": Resource("eng", True), "c3": Resource("other", False),
                          "c4": Resource("c4", True)},
            "volume": {"data": Resource("data", False), "work": Resource("work", True)},
            "image": {"i1": Resource("omi:1", True), "i2": Resource("i2", False)}})
        self.assertIn("-a", self.fake.named("ps")[0])

    def test_unreachable_docker_raises(self):
        # Catches: a dead daemon read as an empty Docker, so every resource looks gone.
        with self.assertRaises(InfraError):
            self.use({LISTS["volume"]: (1, "")}).snapshot()


class SnapshotAfterClean(HostDockerCase):
    """A leftover of the run's throwaway workspaces is `clean`'s to report, never a change on the host."""

    def test_a_leftover_that_went_the_second_time_is_no_change(self):
        # Catches: the squad's own cleanup reported to the user as `gone volume`.
        for kind, row in (("container", "v1 v1 {}\n"), ("volume", "v1 v1 {}\n"), ("image", "v1 img:1\n")):
            with self.subTest(kind):
                self.tearDown()
                label = self.workspace(f"{kind}/one")
                refused = tuple(REMOVALS[list(LISTS).index(kind)])
                filtered, everything = self.labelled(kind, label), LISTS[kind]
                host = self.use({self.labelled("image", "own"): (0, ""),
                                 filtered: (0, row.format(label)), everything: (0, row.format(label)),
                                 refused: (1, "")})
                self.assertEqual(len(host.clean("OMI-9")), 1)
                before = host.snapshot()
                del self.fake.answers[refused]
                self.assertEqual(host.clean("OMI-9"), [])
                self.fake.answers[filtered] = self.fake.answers[everything] = (0, "")
                self.assertEqual(changes(before, host.snapshot()), [])

    def test_a_leftover_that_stays_is_named_once(self):
        # Catches: a volume made during the run named as `new volume` and again as `not removed`.
        label = self.workspace("one")
        host = self.use({("docker", "volume", "rm"): (1, "")})
        self.assertEqual(host.clean("OMI-9"), [])
        before = host.snapshot()
        self.fake.answers[self.labelled("volume", label)] = (0, f"v1 v1 {label}\n")
        self.fake.answers[LISTS["volume"]] = (0, f"v1 v1 {label}\nother other\n")
        self.assertEqual(host.clean("OMI-9"), ["not removed: volume v1: docker volume failed"])
        self.assertEqual(changes(before, host.snapshot()), ["new volume other"])


class Clean(HostDockerCase):
    def test_removes_only_what_carries_a_scratch_workspace_label(self):
        # Catches: another project's container removed, a nested workspace missed, or a volume removed before the
        # container that holds it, or a container's anonymous volumes left behind (no `-v`).
        one, two = self.workspace("one"), self.workspace("deep/er/Two ws")
        (self.scratch / "plain").mkdir()
        host = self.use({
            self.labelled("container", one): (0, "c1 a\n"), self.labelled("container", two): (0, "c2 b\n"),
            self.labelled("volume", two): (0, "v2 v2\n"),
            self.labelled("image", one): (0, "i1 img:1\ni1 img:2\ni3 <none>:<none>\ni4 repo:<none>\n"),
            LISTS["container"]: (0, "foreign foreign\n")})
        self.assertEqual(host.clean("OMI-9"), [])
        removed = self.removals()
        self.assertCountEqual(removed[:2], [["docker", "rm", "-f", "-v", "c1"], ["docker", "rm", "-f", "-v", "c2"]])
        self.assertEqual(removed[2:], [["docker", "volume", "rm", "v2"], ["docker", "rmi", "img:1"],
                                       ["docker", "rmi", "img:2"], ["docker", "rmi", "i3"], ["docker", "rmi", "i4"]])
        listed = {a for c in self.fake.calls for a in c if a.startswith("label=")}
        self.assertEqual(listed, {f"label=omi.squad={one}", f"label=omi.squad={two}"})
        self.assertFalse(self.scratch.exists())

    def test_empty_or_missing_scratch_removes_nothing_from_docker(self):
        # Catches: an unfiltered listing (so a removal of everything) when no workspace was made.
        host = self.use({LISTS["container"]: (0, "foreign foreign\n")})
        self.assertEqual(host.clean("OMI-9"), [])
        self.scratch.mkdir(parents=True)
        self.assertEqual(host.clean("OMI-9"), [])
        self.assertEqual(self.fake.calls, [])
        self.assertFalse(self.scratch.exists())

    def test_a_failed_removal_is_named_and_the_rest_goes_on(self):
        # Catches: one volume in use leaving the images and the scratch folder behind, or staying unsaid.
        label = self.workspace("one")
        host = self.use({
            self.labelled("volume", label): (0, "v1 v1\n"), self.labelled("image", label): (0, "i1 img:1\n"),
            ("docker", "volume", "rm"): (1, "")})
        self.assertEqual(host.clean("OMI-9"), ["not removed: volume v1: docker volume failed"])
        self.assertIn(["docker", "rmi", "img:1"], self.removals())
        self.assertFalse(self.scratch.exists())

    def test_a_second_clean_tries_again_and_tells_what_is_true_then(self):
        # Catches: a volume that went the second time still named, or one that stayed forgotten once its workspace
        # folder (and so its label) is gone.
        label = self.workspace("one")
        volumes, refused = self.labelled("volume", label), ("docker", "volume", "rm")
        host = self.use({volumes: (0, "v1 v1\n"), refused: (1, "")})
        line = "not removed: volume v1: docker volume failed"
        self.assertEqual(host.clean("OMI-9"), [line])
        self.assertFalse(self.scratch.exists())
        self.assertEqual(host.clean("OMI-9"), [line])
        del self.fake.answers[refused]
        self.assertEqual(host.clean("OMI-9"), [])
        self.fake.answers[volumes] = (0, "")   # gone by itself
        self.fake.answers[refused] = (1, "")
        self.assertEqual(host.clean("OMI-9"), [])
        self.assertEqual(host.clean("OMI-8"), [])   # another run's workspaces are not its business

    def test_failed_listing_raises_and_keeps_the_scratch_folder(self):
        # Catches: the folders deleted while Docker is away, so no later run can find what to remove.
        self.workspace("one")
        with self.assertRaises(InfraError):
            self.use({LISTS["container"]: (1, "")}).clean("OMI-9")
        self.assertTrue((self.scratch / "one" / ".omi").is_dir())

    def test_read_only_files_do_not_keep_the_folder(self):
        # Catches: `.git/objects` stopping the removal: a read-only file on Windows, a read-only folder elsewhere.
        self.workspace("one")
        objects = self.scratch / "one" / ".git" / "objects"
        objects.mkdir(parents=True)
        (objects / "ab").write_text("x", encoding="utf-8")
        (objects / "ab").chmod(0o444)
        objects.chmod(0o555)
        self.assertEqual(self.use({}).clean("OMI-9"), [])
        self.assertFalse(self.scratch.exists())

    def test_a_link_out_of_the_scratch_folder_is_not_followed(self):
        # Catches: the target of a link, outside the scratch folder, deleted or made writable.
        outside = Path(self._tmp.name) / "outside"
        outside.mkdir()
        (outside / "keep").write_text("x", encoding="utf-8")
        (outside / "keep").chmod(0o444)
        mode = (outside / "keep").stat().st_mode
        self.workspace("one")
        try:
            (self.scratch / "one" / "dir").symlink_to(outside, target_is_directory=True)
            (self.scratch / "one" / "file").symlink_to(outside / "keep")
        except OSError as exc:
            self.skipTest(f"no symlinks here: {exc}")
        self.assertEqual(self.use({}).clean("OMI-9"), [])
        self.assertFalse(self.scratch.exists())
        self.assertEqual((outside / "keep").stat().st_mode, mode)

    def test_a_folder_that_stays_is_named(self):
        self.scratch.mkdir(parents=True)
        with mock.patch("shutil.rmtree", side_effect=PermissionError("in use")):
            self.assertEqual(self.use({}).clean("OMI-9"), [f"not removed: folder {self.scratch}: in use"])


if __name__ == "__main__":
    unittest.main()
