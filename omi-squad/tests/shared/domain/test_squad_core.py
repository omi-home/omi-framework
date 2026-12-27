"""Squad core: the verify line each container role reads."""
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts scripts/ on sys.path)
from omi_squad.shared.domain import squad_core as squad_core_mod
from omi_squad.shared.domain.errors import ConfigError

REAL = Path(__file__).resolve().parents[4] / "omi-skills" / "core" / "core.md"
ENGINEER_LINE = ("- **Verify before claiming done.** Run the test files of your own task and the omi-lint "
                 "command at the end of your task packet's `## Files` section, read the output, and only "
                 "then say done, fixed or passing. The squad's gate runs the full suites: do not run them.")


class SquadCore(unittest.TestCase):
    def setUp(self):
        self.core = REAL.read_text(encoding="utf-8")

    def test_engineer_core_has_the_squads_verify_line(self):
        # Catches: a squad engineer reading the host's full-suite verify command (or the literal
        # `{verify}` placeholder) instead of being told to leave the full suites to the gate.
        result = squad_core_mod.squad_core(self.core, "engineer")
        lines = result.splitlines()
        self.assertIn(ENGINEER_LINE, lines)
        self.assertNotIn("{verify}", result)
        self.assertNotIn("{check}", result)
        original = self.core.splitlines()
        replaced = [i for i, line in enumerate(original) if line.startswith("- **Verify before claiming done.**")]
        self.assertEqual(len(replaced), 1)   # the real core.md carries exactly one such line
        self.assertEqual(len(lines), len(original))
        self.assertEqual(lines[:replaced[0]], original[:replaced[0]])
        self.assertEqual(lines[replaced[0] + 1:], original[replaced[0] + 1:])

    def test_lint_command(self):
        # Catches: the engineer sent to another check than the gate's, or to another task's lint.json.
        self.assertEqual(squad_core_mod.lint_command("OMI-2"), "python3 /opt/omi/omi-lint/scripts/omi-lint.py "
                                                               "check --root /ws --task /runs/OMI-2/lint.json")

    def test_lint_job_is_the_gate_job_on_the_task_file(self):
        # Catches: the engineer's gate_job lint argv drifting from the gate's (the two must change together).
        self.assertEqual(squad_core_mod.lint_job("OMI-2"),
                         ("gate_job", "lint", "--root", "/ws", "--task", "/runs/OMI-2/lint.json"))

    def test_other_roles_core_has_no_verify_line(self):
        # Catches: the reviewer (which re-runs no test) or quality control being told to run the
        # project's own test files, or reading the literal `{verify}` / `{check}` placeholders.
        for role in ("reviewer", "quality-control-engineer"):
            with self.subTest(role=role):
                result = squad_core_mod.squad_core(self.core, role)
                self.assertNotIn("**Verify before claiming done.**", result)
                self.assertNotIn("{verify}", result)
                self.assertNotIn("{check}", result)
                original = self.core.splitlines()
                removed = [line for line in original if line.startswith("- **Verify before claiming done.**")]
                self.assertEqual(len(removed), 1)
                self.assertEqual(result.splitlines(),
                                 [line for line in original if line is not removed[0]])

    def test_missing_verify_line_raises(self):
        # Catches: a later omi-skills core.md losing its verify line shipping the wrong text
        # silently into the agent images instead of failing the build.
        bad = "# conventions\n\n- **Reply in the user's language.**\n"
        with self.assertRaises(ConfigError) as ctx:
            squad_core_mod.squad_core(bad, "engineer")
        self.assertIn("core/core.md", str(ctx.exception))

    def test_duplicated_verify_line_raises(self):
        # Catches: two verify lines in core.md leaving one behind (with its `{verify}` placeholder)
        # for a container agent to read as its instructions.
        line = next(l for l in self.core.splitlines() if l.startswith("- **Verify before claiming done.**"))
        bad = self.core + "\n" + line + "\n"
        with self.assertRaises(ConfigError) as ctx:
            squad_core_mod.squad_core(bad, "reviewer")
        self.assertIn("core/core.md", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
