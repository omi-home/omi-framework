"""What a quality control run changed on the host's Docker, from two snapshots."""
import unittest

import helpers  # noqa: F401  (puts the plugin scripts on sys.path)
from omi_squad.quality.domain.docker_changes import Resource, changes

KINDS = ("container", "volume", "image")


def snapshot(**kinds):
    return {kind: kinds.get(kind, {}) for kind in KINDS}


class Changes(unittest.TestCase):
    def test_new_and_gone_are_named_and_sorted(self):
        # Catches: another project's lost container, or a leftover, that the user never hears of.
        before = snapshot(container={"c1": Resource("db", False)}, image={"i1": Resource("app:1", False)})
        after = snapshot(container={"c2": Resource("web", False)}, volume={"v1": Resource("data", False)})
        self.assertEqual(changes(before, after),
                         ["gone container db", "gone image app:1", "new container web", "new volume data"])

    def test_same_name_with_another_id_is_a_change(self):
        # Catches: comparing names, which hides a container removed and created again.
        before = snapshot(container={"c1": Resource("db", False)})
        after = snapshot(container={"c2": Resource("db", False)})
        self.assertEqual(changes(before, after), ["gone container db", "new container db"])

    def test_new_resources_of_this_workspace_are_left_out(self):
        # Catches: the containers of a concurrent engineer run reported as leftovers.
        after = {kind: {"x": Resource("own", True)} for kind in KINDS}
        self.assertEqual(changes(snapshot(), after), [])

    def test_of_this_workspace_only_a_gone_image_is_left_out(self):
        # Catches: an image replaced by a concurrent build reported, or a lost own container or volume kept quiet.
        before = {kind: {"x": Resource("own", True)} for kind in KINDS}
        self.assertEqual(changes(before, snapshot()), ["gone container own (this workspace's own)",
                                                       "gone volume own (this workspace's own)"])

    def test_nothing_changed(self):
        same = snapshot(container={"c1": Resource("db", False)}, volume={"v1": Resource("data", True)})
        self.assertEqual(changes(same, same), [])


if __name__ == "__main__":
    unittest.main()
