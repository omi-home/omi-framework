"""mirror.expected_source / expected_test: tests mirror their source module."""
import unittest

import helpers  # noqa: F401

from omi_check.architecture.domain import mirror

PACKAGES = {"omi_squad": "omi-squad/scripts/omi_squad"}


class ExpectedSource(unittest.TestCase):
    def test_plugin_layered_test(self):
        # Catches: a mirrored test not mapped back to its layered source module.
        self.assertEqual(
            mirror.expected_source("omi-squad/tests/pipeline/use_cases/test_gate.py", "plugin", PACKAGES),
            "omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py")

    def test_plugin_shared_and_entry_tests(self):
        # Catches: shared/<layer>/ and entry/ mirrors missed (plan Global Constraints).
        self.assertEqual(
            mirror.expected_source("omi-squad/tests/shared/adapters/test_docker.py", "plugin", PACKAGES),
            "omi-squad/scripts/omi_squad/shared/adapters/test_docker.py".replace("test_docker", "docker"))
        self.assertEqual(
            mirror.expected_source("omi-squad/tests/entry/test_run.py", "plugin", PACKAGES),
            "omi-squad/scripts/omi_squad/entry/run.py")

    def test_exempt_files(self):
        # Catches: helpers/conftest/fakes/fixtures/e2e forced to mirror a source file.
        for rel in ("omi-squad/tests/pipeline/use_cases/helpers.py",
                    "omi-squad/tests/conftest.py",
                    "omi-squad/tests/fake_squad.py",
                    "omi-squad/tests/fixtures/x.py",
                    "omi-squad/tests/e2e/test_flow.py",
                    "omi-squad/tests/pipeline/use_cases/__init__.py"):
            with self.subTest(rel=rel):
                self.assertIsNone(mirror.expected_source(rel, "plugin", PACKAGES))

    def test_document_folder_test_is_exempt(self):
        # Catches: test_skills.py (tests the skills/ documents) forced to mirror a module.
        self.assertIsNone(mirror.expected_source("omi-squad/tests/test_skills.py", "plugin", PACKAGES))

    def test_python_stack(self):
        # Catches: python src/<pkg>/features/... mirror not resolved.
        self.assertEqual(
            mirror.expected_source("tests/orders/use_cases/test_place.py", "python"),
            "src/app/features/orders/use_cases/place.py")


class ExpectedTest(unittest.TestCase):
    def test_plugin_is_inverse_of_expected_source(self):
        # Catches: expected_test not inverting expected_source for the plugin stack.
        src = "omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py"
        self.assertEqual(mirror.expected_test(src, "plugin", PACKAGES),
                         "omi-squad/tests/pipeline/use_cases/test_gate.py")
        self.assertEqual(
            mirror.expected_source(mirror.expected_test(src, "plugin", PACKAGES), "plugin", PACKAGES),
            src)

    def test_plugin_shared_and_entry(self):
        # Catches: shared/entry sources not mapped to their mirrored tests.
        self.assertEqual(mirror.expected_test("omi-squad/scripts/omi_squad/shared/adapters/docker.py",
                                              "plugin", PACKAGES),
                         "omi-squad/tests/shared/adapters/test_docker.py")
        self.assertEqual(mirror.expected_test("omi-squad/scripts/omi_squad/entry/cli/run.py",
                                              "plugin", PACKAGES),
                         "omi-squad/tests/entry/cli/test_run.py")

    def test_python_stack(self):
        # Catches: python sources not mapped to tests/<feature>/<layer>/test_x.py.
        self.assertEqual(mirror.expected_test("src/app/features/orders/domain/order.py", "python"),
                         "tests/orders/domain/test_order.py")

    def test_js_round_trip(self):
        # Catches: JS item.test.mjs <-> item.js mirror in either direction.
        src = "web/items/model/item.js"
        test = "tests/web/items/model/item.test.mjs"
        self.assertEqual(mirror.expected_source(test, "plugin"), src)
        self.assertEqual(mirror.expected_test(src, "plugin"), test)

    def test_no_packages_map_still_works_for_plugin(self):
        # Catches: the two-argument form (plan Interface) breaking with no package map.
        self.assertEqual(mirror.expected_source("omi-squad/tests/pipeline/use_cases/test_gate.py", "plugin"),
                         "omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py")


if __name__ == "__main__":
    unittest.main()
