"""Refusals for a group and for a sub-task whose group is half done (pure)."""
import unittest

from omi_squad.pipeline.domain.groups import half_done, refusal


class Groups(unittest.TestCase):
    def test_half_done(self):
        for stage in (None, "ready", "done"):
            with self.subTest(stage=stage):
                self.assertFalse(half_done({"key": "OMI-5", "stage": stage}))
        for stage in ("running", "fixing", "gate", "review", "merging", "waiting", "blocked"):
            with self.subTest(stage=stage):
                self.assertTrue(half_done({"key": "OMI-5", "stage": stage}))

    def test_refusal(self):
        group = {"key": "OMI-5", "kind": "task", "stage": "waiting", "parent": "OMI-1",
                 "sub_tasks": ["OMI-7", "OMI-8"]}
        half_done_group = dict(group, stage="waiting")
        ready_group = dict(group, stage="ready")
        feature = {"key": "OMI-1", "kind": "feature", "stage": "ready", "parent": None}
        cases = [
            ("group, half done", half_done_group, None,
             "it has sub-tasks and work of its own: run 'omi_squad.py split OMI-5'"),
            ("group, else", ready_group, None,
             "it has sub-tasks: run them instead: OMI-7, OMI-8"),
            ("sub-task of a half done group",
             {"key": "OMI-7", "kind": "task", "stage": "ready", "parent": "OMI-5"}, half_done_group,
             "OMI-5 above it has work of its own: run 'omi_squad.py split OMI-5' first"),
            ("sub-task of any other group",
             {"key": "OMI-7", "kind": "task", "stage": "ready", "parent": "OMI-5"}, ready_group, None),
            ("a task under a feature",
             {"key": "OMI-4", "kind": "task", "stage": "ready", "parent": "OMI-1"}, feature, None),
            ("an item without a parent",
             {"key": "OMI-1", "kind": "feature", "stage": "ready", "parent": None}, None, None),
        ]
        for name, item, parent, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(refusal(item, parent), expected)


if __name__ == "__main__":
    unittest.main()
