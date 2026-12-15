"""Harness registry: the adapter module of a harness name; None is Claude Code."""
import unittest

import helpers  # noqa: F401  (puts scripts/ on sys.path)
from omi_squad.shared.adapters.harness import claudecode, registry
from omi_squad.shared.domain.errors import ConfigError


class Registry(unittest.TestCase):
    def test_adapter_registry(self):
        self.assertIs(registry.adapter("claudecode"), claudecode)
        self.assertIs(registry.adapter(None), claudecode)   # run files older than the adapter split
        with self.assertRaisesRegex(ConfigError, "unknown harness 'nope'"):
            registry.adapter("nope")

    def test_adapters_registers_both_harnesses(self):
        self.assertIs(registry.ADAPTERS["claudecode"], claudecode)
        self.assertIn("opencode", registry.ADAPTERS)


if __name__ == "__main__":
    unittest.main()
