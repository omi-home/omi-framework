"""check_plan: a plan may only create files inside the layout (flat source / unmirrored test)."""
import tempfile
import unittest

import helpers  # noqa: F401
from helpers import make_project

from omi_check.config import load_config
from omi_check.architecture.use_cases.check_plan import check_plan

BASE = {
    "omi-squad/scripts/omi_squad/__init__.py": "",
    "omi-squad/scripts/omi_squad/pipeline/__init__.py": "",
    "omi-squad/scripts/omi_squad/pipeline/use_cases/__init__.py": "",
    "omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py": "",
}


def cfg_for(files, architecture=True):
    tmp = tempfile.mkdtemp()
    config = {"apps": [{"path": ".", "stack": "plugin"}]}
    if architecture is not None:
        config["architecture"] = architecture
    root = make_project(tmp, config, files)
    return load_config(root)


def plan(*bullets, task=1):
    return (f"# Plan\n\n### Task {task}: Alpha\n\n**Depends:** none - **Risk:** low\n\n"
            f"**Files:**\n" + "\n".join(bullets) + "\n")


def findings(plan_text, files=None, architecture=True):
    return check_plan(cfg_for(files or BASE, architecture), plan_text)


class CheckPlan(unittest.TestCase):
    def test_flat_create_is_refused(self):
        # Catches: a Create: of a flat feature file (pipeline/helpers.py) accepted by the plan check.
        found = findings(plan("- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`"))
        self.assertEqual(len(found), 1)
        task, path, problem, fix = found[0]
        self.assertEqual((task, path), (1, "omi-squad/scripts/omi_squad/pipeline/helpers.py"))
        self.assertIn("flat", problem)
        self.assertIn("pipeline/{domain,use_cases,adapters}/", fix)

    def test_unmirrored_test_create_is_refused(self):
        # Catches: a Create: of tests/test_misc.py accepted although no misc module exists or is created.
        found = findings(plan("- Create: `omi-squad/tests/test_misc.py`"))
        self.assertEqual(len(found), 1)
        task, path, problem, fix = found[0]
        self.assertEqual((task, path), (1, "omi-squad/tests/test_misc.py"))
        self.assertIn("mirror", problem)
        self.assertEqual(fix, "test one module per file")

    def test_layered_pair_is_clean(self):
        # Catches: a layered source and its mirrored test, both created by one plan, refused.
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py`",
            "- Create: `omi-squad/tests/pipeline/use_cases/test_dispatch.py`"))
        self.assertEqual(found, [])

    def test_test_for_existing_source_is_clean(self):
        # Catches: a Create: test refused although its source module already exists on disk.
        found = findings(plan("- Create: `omi-squad/tests/pipeline/use_cases/test_gate.py`"))
        self.assertEqual(found, [])

    def test_modify_lines_are_never_refused(self):
        # Catches (Review Focus): a Modify:/Test: of a flat file or an unmirrored test refused.
        found = findings(plan(
            "- Modify: `omi-squad/scripts/omi_squad/pipeline.py`",
            "- Modify: `omi-squad/tests/test_misc.py`",
            "- Test: `omi-squad/tests/test_misc.py`"))
        self.assertEqual(found, [])

    def test_task_number_is_reported(self):
        # Catches: a finding in Task 2 blamed on Task 1 (or on no task).
        text = plan("- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py`") + \
               plan("- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`", task=2)
        found = findings(text)
        self.assertEqual([f[0] for f in found], [2])

    def test_exempt_creates_are_clean(self):
        # Catches: __init__.py, entry scripts run by path, exempt tests and docs refused.
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/__init__.py`",
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/__init__.py`",
            "- Create: `omi-skills/scripts/omi-check.py`",
            "- Create: `omi-squad/tests/helpers.py`",
            "- Create: `docs/guide.md`"))
        self.assertEqual(found, [])

    def test_check_plan_itself_does_not_gate_on_flag(self):
        # Catches: check_plan silently returning [] when called directly on a bad plan.
        # (The flag gates in cli; check_plan(cfg, text) checks whatever cfg it is given.)
        found = findings(plan("- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`"),
                         architecture=False)
        self.assertEqual(len(found), 1)


if __name__ == "__main__":
    unittest.main()
