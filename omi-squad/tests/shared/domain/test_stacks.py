"""Stacks: which image layers a workspace needs."""
import unittest

import helpers  # noqa: F401  (puts scripts/ on sys.path)
from omi_squad.shared.domain import stacks as stacks_mod
from omi_squad.shared.domain.errors import ConfigError


class Stacks(unittest.TestCase):
    def test_plugin_stack_has_no_layer(self):
        self.assertEqual(stacks_mod.stacks_of([{"path": "fw", "stack": "plugin"}]), [])

    def test_typescript_stack_has_no_layer(self):
        # Catches: a TypeScript API failing the squad config check for having no image layer.
        self.assertEqual(stacks_mod.stacks_of([{"path": "api", "stack": "typescript"}]), [])

    def test_stacks_of(self):
        self.assertEqual(stacks_mod.stacks_of([{"stack": "go", "database": "postgres"}, {"stack": "nextjs"}]),
                         ["go", "postgres"])
        self.assertEqual(stacks_mod.stacks_of([{"stack": "react"}]), [])
        with self.assertRaises(ConfigError) as ctx:
            stacks_mod.stacks_of([{"stack": "go"}, {"stack": "rust"}])
        self.assertIn("skills.apps[1].stack 'rust'", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
