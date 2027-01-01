"""Group and feature helpers of shared/domain/kinds."""
import unittest

from omi_squad.shared.domain.kinds import is_group, owner_of, plan_feature


BY_KEY = {
    "OMI-1": {"key": "OMI-1", "kind": "feature", "parent": None},
    "OMI-2": {"key": "OMI-2", "kind": "task", "parent": "OMI-1"},
    "OMI-3": {"key": "OMI-3", "kind": "task", "parent": "OMI-2"},
    "OMI-4": {"key": "OMI-4", "kind": "bug", "parent": "OMI-1"},
    "OMI-5": {"key": "OMI-5", "kind": "task", "parent": "OMI-4"},
    "OMI-6": {"key": "OMI-6", "kind": "chore", "parent": "OMI-1"},
    "OMI-7": {"key": "OMI-7", "kind": "task", "parent": "OMI-6"},
    "OMI-10": {"key": "OMI-10", "kind": "task", "parent": "OMI-11"},
    "OMI-11": {"key": "OMI-11", "kind": "task", "parent": "OMI-10"},
    "OMI-12": {"key": "OMI-12", "kind": "task", "parent": "OMI-12"},
}


class Kinds(unittest.TestCase):
    def test_is_group(self):
        for item, expected in (({}, False), ({"sub_tasks": []}, False),
                               ({"sub_tasks": ["OMI-3"]}, True)):
            with self.subTest(item=item):
                self.assertEqual(expected, is_group(item))

    def test_owner_of(self):
        for item, expected in (
            ({"key": "OMI-1"}, None),
            ({"key": "OMI-1", "parent": None}, None),
            ({"key": "OMI-2", "parent": "OMI-1"}, "OMI-1"),
            ({"key": "OMI-3", "parent": "OMI-2"}, "OMI-1"),
            ({"key": "OMI-5", "parent": "OMI-4"}, "OMI-1"),
            ({"key": "OMI-7", "parent": "OMI-6"}, "OMI-1"),
            ({"key": "OMI-9", "parent": "OMI-8"}, "OMI-8"),
            ({"key": "OMI-10", "parent": "OMI-11"}, None),
            ({"key": "OMI-12", "parent": "OMI-12"}, None),
        ):
            with self.subTest(item=item):
                self.assertEqual(expected, owner_of(item, BY_KEY))

    def test_plan_feature(self):
        for tasks, expected in (
            ([], None),
            ([{"key": "OMI-1", "parent": None}], None),
            ([{"key": "OMI-2", "parent": "OMI-1"}], "OMI-1"),
            ([{"key": "OMI-3", "parent": "OMI-2"}, {"key": "OMI-2", "parent": "OMI-1"}], "OMI-1"),
            ([{"key": "OMI-2", "parent": "OMI-1"}, {"key": "OMI-3", "parent": "OMI-2"}], "OMI-1"),
            ([{"key": "OMI-3", "parent": "OMI-8"}], "OMI-8"),
        ):
            with self.subTest(tasks=tasks):
                self.assertEqual(expected, plan_feature(tasks))


if __name__ == "__main__":
    unittest.main()
