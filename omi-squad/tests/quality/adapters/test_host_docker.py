"""The host's Docker around a quality control run: what is listed, and what of a throwaway workspace is removed."""
import json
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
COMPOSE_LIST = ("docker", "ps", "-a", "--filter", "label=com.docker.compose.project")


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
        listed = {a for c in self.fake.calls for a in c if a.startswith("label=omi.squad")}
        self.assertEqual(listed, {f"label=omi.squad={one}", f"label=omi.squad={two}"})
        self.assertFalse(self.scratch.exists())

    def test_empty_or_missing_scratch_removes_nothing_from_docker(self):
        # Catches: an unfiltered listing (so a removal of everything) when no workspace was made.
        host = self.use({LISTS["container"]: (0, "foreign foreign\n")})
        self.assertEqual(host.clean("OMI-9"), [])
        self.scratch.mkdir(parents=True)
        self.assertEqual(host.clean("OMI-9"), [])
        self.assertEqual([c[:5] for c in self.fake.calls], [list(COMPOSE_LIST)] * 2)   # the Compose stacks only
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


class CleanCompose(HostDockerCase):
    """A Compose stack the agent started from the scratch folder carries no workspace label: its working folder
    label ties it to the run."""

    def stacks(self, *rows, before=(), record=True):
        """The host with Compose containers `(id, project, working folder)`, and each project's volume and network
        `<project>_data` / `<project>_default`. `before`: the volume and network names there before the run, recorded
        when `record`. Records whether the scratch folder was still there at each removal."""
        self.scratch.mkdir(parents=True, exist_ok=True)
        answers = {COMPOSE_LIST: (0, "".join(f"{id_}\t{id_}-name\t{project}\t{folder}\n"
                                             for id_, project, folder in rows))}
        for project in {project for _, project, _ in rows}:
            only = ("--filter", f"label=com.docker.compose.project={project}")
            answers[("docker", "volume", "ls", *only)] = (0, f"{project}_data\n")
            answers[("docker", "network", "ls", *only)] = (0, f"{project}_default\n")
        for kind in ("volume", "network"):
            answers[("docker", kind, "ls", "--format")] = (0, "".join(f"{n}\n" for n in before))
        host = self.use(answers)
        fake, self.folder_at_removal = self.fake, []

        def run(argv, **kwargs):
            if "rm" in argv[1:3]:
                self.folder_at_removal.append(self.scratch.exists())
            return fake(argv, **kwargs)
        patch = mock.patch.object(docker_cli, "run", run)
        patch.start()
        self.addCleanup(patch.stop)
        if record:
            host.record("OMI-9")
            fake.calls.clear()
        return host

    def compose_removals(self):
        return [c for c in self.fake.calls if "rm" in c[1:3]]

    def test_a_stack_from_the_scratch_folder_goes_with_its_volumes_and_networks(self):
        # Catches: a cut-off run's stack left running for the next one, its data or network kept, a volume removed
        # while a container still holds it, or the folder gone first.
        inside = docker_path(self.scratch / "ws1" / "deploy")
        host = self.stacks(("c1", "app", inside), ("c2", "app", docker_path(self.scratch)))
        self.assertEqual(host.clean("OMI-9"), [])
        self.assertEqual(self.compose_removals(), [
            ["docker", "rm", "-f", "-v", "c1"], ["docker", "rm", "-f", "-v", "c2"],
            ["docker", "volume", "rm", "app_data"], ["docker", "network", "rm", "app_default"]])
        self.assertEqual(self.folder_at_removal, [True] * 4)
        self.assertFalse(self.scratch.exists())

    def test_a_stack_from_elsewhere_or_beside_the_scratch_folder_stays(self):
        # Catches: another project's stack removed, or a folder that only starts with the scratch folder's name
        # (`OMI-9-2`, `OMI-90`) taken for it.
        for folder in ("/home/user/shop", docker_path(self.scratch.parent / "OMI-9-2"),
                       docker_path(self.scratch.parent / "OMI-90" / "ws"), ""):
            with self.subTest(folder=folder):
                host = self.stacks(("c1", "shop", folder))
                self.assertEqual(host.clean("OMI-9"), [])
                self.assertEqual(self.compose_removals(), [])
                self.assertEqual([c for c in self.fake.calls if c[1] in ("volume", "network")], [])

    def test_a_project_name_shared_with_a_stack_elsewhere_keeps_its_volumes_and_networks(self):
        # Catches: the data of somebody else's stack of the same project name removed with the run's own one.
        host = self.stacks(("c1", "app", docker_path(self.scratch / "ws1")), ("c3", "app", "/home/user/app"))
        self.assertEqual(host.clean("OMI-9"), [
            "Compose project app also runs from outside the scratch folder: only its containers from the scratch "
            "folder were removed, its volumes and networks stayed"])
        self.assertEqual(self.compose_removals(), [["docker", "rm", "-f", "-v", "c1"]])

    def test_a_failed_removal_is_named(self):
        host = self.stacks(("c1", "app", docker_path(self.scratch)))
        self.fake.answers = {("docker", "network", "rm"): (1, ""), **self.fake.answers}
        self.assertEqual(host.clean("OMI-9"), ["not removed: network app_default: docker network failed"])


    def test_a_volume_or_network_there_before_the_run_stays(self):
        # Catches: another stack's data removed because the run's stack took the same project name, after that
        # stack's containers were gone.
        host = self.stacks(("c1", "app", docker_path(self.scratch)), before=("app_data", "app_default", "bridge"))
        self.assertEqual(host.clean("OMI-9"), ["kept: volume app_data: it was there before the run",
                                               "kept: network app_default: it was there before the run"])
        self.assertEqual(self.compose_removals(), [["docker", "rm", "-f", "-v", "c1"]])

    def test_a_volume_the_run_made_goes(self):
        host = self.stacks(("c1", "app", docker_path(self.scratch)), before=("other_data", "bridge"))
        self.assertEqual(host.clean("OMI-9"), [])
        self.assertIn(["docker", "volume", "rm", "app_data"], self.compose_removals())

    def test_a_clean_after_a_killed_run_reads_its_record(self):
        # Catches: the record kept only in the killed process, so the next run's clean removes nothing it made.
        self.stacks(("c1", "app", docker_path(self.scratch)), before=("bridge",))
        record = self.scratch.parent / "OMI-9.docker.json"
        self.assertTrue(record.is_file())
        self.assertFalse(record.is_relative_to(self.scratch))   # out of the agent's reach
        self.assertEqual(HostDocker(self.sq).clean("OMI-9"), [])
        self.assertEqual(self.compose_removals()[1:], [["docker", "volume", "rm", "app_data"],
                                                       ["docker", "network", "rm", "app_default"]])

    def next_run(self):
        """The squad of the next run: a new process, so nothing but what is on disk is known."""
        return HostDocker(self.sq)

    def state(self):
        return json.loads((self.scratch.parent / "OMI-9.docker.json").read_text(encoding="utf-8"))

    def test_no_record_removes_no_volume_and_no_network(self):
        # Catches: a volume removed although nothing says it was not there before the run.
        for text in (None, "not json", "{}", "[]"):
            with self.subTest(text=text):
                host = self.stacks(("c1", "app", docker_path(self.scratch)), record=False)
                record = self.scratch.parent / "OMI-9.docker.json"
                record.unlink(missing_ok=True)
                if text:
                    record.write_text(text, encoding="utf-8")
                lines = ["not removed: volume app_data: no record of what was there before the run",
                         "not removed: network app_default: no record of what was there before the run"]
                self.assertEqual(host.clean("OMI-9"), lines)
                self.assertEqual(self.compose_removals(), [["docker", "rm", "-f", "-v", "c1"]])
                self.fake.answers[COMPOSE_LIST] = (0, "")   # its containers went: still named, nothing removed
                self.fake.calls.clear()
                self.assertEqual(self.next_run().clean("OMI-9"), ["not removed: Compose project app: no container of it is left in the scratch folder and the names it made are not known"])
                self.assertEqual(self.compose_removals(), [])

    def test_a_failed_volume_removal_is_tried_again_once_the_containers_are_gone(self):
        # Catches: a volume that stayed forgotten once its project's containers were removed, or the list only in
        # the process that failed.
        host = self.stacks(("c1", "app", docker_path(self.scratch)))
        refused = ("docker", "volume", "rm")
        self.fake.answers = {refused: (1, ""), **self.fake.answers}
        line = "not removed: volume app_data: docker volume failed"
        self.assertEqual(host.clean("OMI-9"), [line])
        self.assertEqual(self.state()["retry"], {"app": {"volumes": ["app_data"], "networks": []}})
        self.fake.answers[COMPOSE_LIST] = (0, "")   # its containers went the first time
        self.assertEqual(self.next_run().clean("OMI-9"), [line])   # failed twice: still named
        del self.fake.answers[refused]
        self.fake.calls.clear()
        self.assertEqual(self.next_run().clean("OMI-9"), [])
        self.assertIn(["docker", "volume", "rm", "app_data"], self.compose_removals())
        self.assertEqual(self.state()["retry"], {})
        self.fake.calls.clear()
        self.assertEqual(self.next_run().clean("OMI-9"), [])   # gone: no longer tried
        self.assertEqual([c for c in self.fake.calls if c[1] == "volume"], [])

    def host_has(self, *volumes):
        """The host's volumes a new `record` lists (no network beside the default one)."""
        self.fake.answers[("docker", "volume", "ls", "--format")] = (0, "".join(f"{v}\n" for v in volumes))
        self.fake.answers[("docker", "network", "ls", "--format")] = (0, "bridge\n")

    def test_a_volume_the_run_failed_to_remove_is_left_out_of_the_next_record(self):
        # Catches: the next run's record naming the volume the last run made, so it is kept for good.
        host = self.stacks(("c1", "app", docker_path(self.scratch)), before=("bridge",))
        refused = ("docker", "volume", "rm")
        self.fake.answers = {refused: (1, ""), **self.fake.answers}
        line = "not removed: volume app_data: docker volume failed"
        self.assertEqual(host.clean("OMI-9"), [line])   # the end of the first run
        self.fake.answers[COMPOSE_LIST] = (0, "")   # its containers went
        run = self.next_run()
        self.assertEqual(run.clean("OMI-9"), [line])   # the start of the next run
        self.host_has("app_data")
        run.record("OMI-9")
        self.assertNotIn("app_data", self.state()["volume"])
        self.assertEqual(self.state()["retry"], {"app": {"volumes": ["app_data"], "networks": []}})
        del self.fake.answers[refused]
        self.fake.calls.clear()
        self.assertEqual(run.clean("OMI-9"), [])   # its end
        self.assertIn(["docker", "volume", "rm", "app_data"], self.compose_removals())

    def test_a_failed_listing_removes_nothing_of_the_project_and_tries_again(self):
        # Catches: the containers removed while the project's volumes are unknown, so no later clean finds them.
        host = self.stacks(("c1", "app", docker_path(self.scratch)), before=("bridge",))
        listing = ("docker", "volume", "ls", "--filter", "label=com.docker.compose.project=app")
        answer = self.fake.answers[listing]
        self.fake.answers[listing] = (1, "")
        self.assertEqual(host.clean("OMI-9"), ["not removed: Compose project app: docker volume failed"])
        self.assertEqual(self.compose_removals(), [])
        self.fake.answers[listing] = answer
        run = self.next_run()
        self.assertEqual(run.clean("OMI-9"), [])   # the start of the next run
        self.assertEqual(self.compose_removals(), [
            ["docker", "rm", "-f", "-v", "c1"], ["docker", "volume", "rm", "app_data"],
            ["docker", "network", "rm", "app_default"]])
        self.fake.answers[COMPOSE_LIST] = (0, "")
        self.host_has()
        run.record("OMI-9")
        self.fake.calls.clear()
        self.assertEqual(run.clean("OMI-9"), [])
        self.assertEqual(self.compose_removals(), [])

    def test_a_failed_listing_keeps_the_project_with_no_container_left(self):
        # Catches: a project forgotten after a failed listing once its containers went by themselves.
        host = self.stacks(("c1", "app", docker_path(self.scratch)), before=("bridge",))
        listing = ("docker", "volume", "ls", "--filter", "label=com.docker.compose.project=app")
        answer = self.fake.answers[listing]
        self.fake.answers[listing] = (1, "")
        self.assertEqual(host.clean("OMI-9"), ["not removed: Compose project app: docker volume failed"])
        self.fake.answers[listing] = answer
        self.fake.answers[COMPOSE_LIST] = (0, "")
        self.fake.calls.clear()
        self.assertEqual(self.next_run().clean("OMI-9"), ["not removed: Compose project app: no container of it is left in the scratch folder and the names it made are not known"])
        self.assertEqual(self.compose_removals(), [])
        self.assertEqual([c for c in self.fake.calls if c[1] in ("volume", "network")], [])
        self.assertEqual(self.state()["retry"], {"app": {"volumes": [], "networks": []}})

    def test_a_volume_there_before_the_first_run_stays_through_the_runs(self):
        # Catches: the retry list taking along a recorded volume of the same project label.
        host = self.stacks(("c1", "app", docker_path(self.scratch)), before=("old_data", "bridge"))
        only = ("--filter", "label=com.docker.compose.project=app")
        self.fake.answers[("docker", "volume", "ls", *only)] = (0, "app_data\nold_data\n")
        refused = ("docker", "volume", "rm")
        self.fake.answers = {refused: (1, ""), **self.fake.answers}
        host.clean("OMI-9")
        self.fake.answers[COMPOSE_LIST] = (0, "")
        run = self.next_run()
        run.clean("OMI-9")
        self.host_has("app_data", "old_data")
        run.record("OMI-9")
        del self.fake.answers[refused]
        self.assertEqual(run.clean("OMI-9"), [])
        removed = [c[-1] for c in self.compose_removals() if c[:3] == ["docker", "volume", "rm"]]
        self.assertNotIn("old_data", removed)
        self.assertIn("app_data", removed)

    def failed_end_of_run_1(self, refused_kind="volume", listed=None):
        """Run 1: its stack in the scratch folder, a refused removal of `refused_kind` at its end clean; then its
        containers are gone. `listed`: what the project label lists from then on."""
        host = self.stacks(("c1", "app", docker_path(self.scratch)), before=("bridge",))
        refused = ("docker", refused_kind, "rm")
        self.fake.answers = {refused: (1, ""), **self.fake.answers}
        host.clean("OMI-9")
        self.fake.answers[COMPOSE_LIST] = (0, "")
        only = ("--filter", "label=com.docker.compose.project=app")
        for kind in ("volume", "network"):
            if listed is not None:
                self.fake.answers[("docker", kind, "ls", *only)] = (0, "".join(
                    f"{n}\n" for k, n in listed if k == kind))
        self.fake.calls.clear()
        return refused

    def test_a_project_cleaned_by_its_label_leaves_the_list(self):
        # Catches: a project kept on the retry list after its label clean removed everything, so a later clean
        # tries names that are gone and names them for good.
        host = self.stacks(("c1", "app", docker_path(self.scratch)), before=("bridge",))
        refused = ("docker", "volume", "rm")
        self.fake.answers = {refused: (1, ""), **self.fake.answers}
        host.clean("OMI-9")
        del self.fake.answers[refused]
        self.assertEqual(self.next_run().clean("OMI-9"), [])   # its containers are still there: by its label
        self.assertEqual(self.state()["retry"], {})

    def test_a_retry_with_no_container_removes_only_its_names(self):
        # Catches: the retry list taken as a licence for every volume of the project label.
        refused = self.failed_end_of_run_1(listed=[("volume", "app_data"), ("volume", "app_cache"),
                                                    ("network", "app_default")])
        del self.fake.answers[refused]
        self.assertEqual(self.next_run().clean("OMI-9"), [])
        self.assertEqual(self.compose_removals(), [["docker", "volume", "rm", "app_data"]])
        self.assertEqual([c for c in self.fake.calls if c[2:3] == ["ls"]], [])

    def test_a_failed_network_is_retried_and_a_later_volume_of_its_label_stays(self):
        # Catches: the user's own volume, made later under the same project label, removed with the run's leftover.
        refused = self.failed_end_of_run_1("network", listed=[("volume", "app_data"), ("network", "app_default")])
        run = self.next_run()
        self.assertEqual(run.clean("OMI-9"), ["not removed: network app_default: docker network failed"])
        self.host_has("app_data")
        run.record("OMI-9")
        self.assertEqual(self.state()["volume"], ["app_data"])
        del self.fake.answers[refused]
        self.assertEqual(run.clean("OMI-9"), [])
        self.assertEqual(self.compose_removals(), [["docker", "network", "rm", "app_default"],
                                                   ["docker", "network", "rm", "app_default"]])

    def test_a_record_leaves_out_only_the_names_on_the_list(self):
        self.failed_end_of_run_1(listed=[("volume", "app_data"), ("volume", "app_cache")])
        self.host_has("app_data", "app_cache")
        self.next_run().record("OMI-9")
        self.assertEqual(self.state()["volume"], ["app_cache"])

    def test_a_record_keeps_the_users_volume_of_an_unlisted_project(self):
        # Catches: a project on the list without names taking the user's volume of its label out of the record.
        host = self.stacks(("c1", "app", docker_path(self.scratch)), before=("bridge",))
        listing = ("docker", "volume", "ls", "--filter", "label=com.docker.compose.project=app")
        answer = self.fake.answers[listing]
        self.fake.answers[listing] = (1, "")
        host.clean("OMI-9")
        self.fake.answers[COMPOSE_LIST] = (0, "")
        run = self.next_run()
        self.assertEqual(run.clean("OMI-9"), ["not removed: Compose project app: no container of it is left in the scratch folder and the names it made are not known"])
        self.fake.answers[listing] = answer
        self.host_has("app_data", "app_default")
        run.record("OMI-9")
        self.assertIn("app_data", self.state()["volume"])
        self.fake.answers[COMPOSE_LIST] = (0, f"c2\tc2-name\tapp\t{docker_path(self.scratch)}\n")   # the run's stack
        self.fake.calls.clear()
        self.assertEqual(run.clean("OMI-9"), ["kept: volume app_data: it was there before the run"])
        self.assertEqual(self.compose_removals(), [["docker", "rm", "-f", "-v", "c2"],
                                                   ["docker", "network", "rm", "app_default"]])

    def test_a_record_with_an_unlisted_project_and_no_readable_record_leaves_nothing_out(self):
        self.stacks(record=False)
        path = self.scratch.parent / "OMI-9.docker.json"
        path.write_text(json.dumps({"retry": {"app": {}}}), encoding="utf-8")
        self.host_has("app_data")
        self.next_run().record("OMI-9")
        self.assertEqual(self.state()["volume"], ["app_data"])

    def test_an_older_record_without_a_retry_list_reads_as_an_empty_one(self):
        self.stacks(("c1", "app", docker_path(self.scratch)), before=("bridge",))
        path = self.scratch.parent / "OMI-9.docker.json"
        path.write_text(json.dumps({"volume": ["bridge"], "network": ["bridge"]}), encoding="utf-8")
        self.assertEqual(self.next_run().clean("OMI-9"), [])
        self.assertIn(["docker", "volume", "rm", "app_data"], self.compose_removals())


if __name__ == "__main__":
    unittest.main()
