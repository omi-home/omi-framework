"""cpu_limit: the CPUs a gate gets from Docker's count, the gate slots and OMI_GATE_CPUS."""
import unittest

from omi_squad.shared.domain.cpu_limit import cpu_limit
from omi_squad.shared.domain.errors import ConfigError


class CpuLimit(unittest.TestCase):
    def test_default_share_of_the_host(self):
        cases = [(14, 2, None, 4), (8, 2, None, 4), (4, 2, None, 2), (2, 2, None, 2), (1, 2, None, 1)]
        for cpus, slots, wanted, expected in cases:
            with self.subTest(cpus=cpus, slots=slots, wanted=wanted):
                self.assertEqual(cpu_limit(cpus, slots, wanted), expected)

    def test_wanted_limit_is_capped_at_the_host(self):
        for wanted, expected in (("6", 6), ("40", 14), ("1", 1)):
            with self.subTest(wanted=wanted):
                self.assertEqual(cpu_limit(14, 2, wanted), expected)

    def test_bad_wanted_is_a_config_error(self):
        for wanted in ("x", "0", "", "-1", "1.5"):
            with self.subTest(wanted=wanted):
                with self.assertRaisesRegex(ConfigError, "^OMI_GATE_CPUS must be a whole number above 0$"):
                    cpu_limit(14, 2, wanted)


if __name__ == "__main__":
    unittest.main()
