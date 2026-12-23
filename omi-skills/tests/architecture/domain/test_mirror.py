"""mirror.expected_sources / expected_test: tests mirror their source module."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.domain import mirror

PACKAGES = {"omi_squad": "omi-squad/scripts/omi_squad"}
# A repo-wide map (review finding): the plugin's own package must win, not the first entry.
MULTI = {"omi_board": "omi-board/scripts/omi_board", "omi_squad": "omi-squad/scripts/omi_squad"}
# Two packages under one plugin (omi-squad: harness + omi_squad): a test may mirror either.
TWO = {"harness": "omi-squad/scripts/harness", "omi_squad": "omi-squad/scripts/omi_squad"}


class ExpectedSource(unittest.TestCase):
    def test_plugin_layered_test(self):
        # Catches: a mirrored test not mapped back to its layered source module.
        self.assertEqual(
            mirror.expected_sources("omi-squad/tests/pipeline/use_cases/test_gate.py", "plugin", PACKAGES),
            ["omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py"])

    def test_plugin_shared_and_entry_tests(self):
        # Catches: shared/<layer>/ and entry/ mirrors missed (plan Global Constraints).
        self.assertEqual(
            mirror.expected_sources("omi-squad/tests/shared/adapters/test_docker.py", "plugin", PACKAGES),
            ["omi-squad/scripts/omi_squad/shared/adapters/docker.py"])
        self.assertEqual(
            mirror.expected_sources("omi-squad/tests/entry/test_run.py", "plugin", PACKAGES),
            ["omi-squad/scripts/omi_squad/entry/run.py"])

    def test_exempt_files(self):
        # Catches: helpers/conftest/fakes/fixtures/e2e forced to mirror a source file.
        for rel in ("omi-squad/tests/pipeline/use_cases/helpers.py",
                    "omi-squad/tests/conftest.py",
                    "omi-squad/tests/fake_squad.py",
                    "omi-squad/tests/fixtures/x.py",
                    "omi-squad/tests/e2e/test_flow.py",
                    "omi-squad/tests/pipeline/use_cases/__init__.py"):
            with self.subTest(rel=rel):
                self.assertEqual(mirror.expected_sources(rel, "plugin", PACKAGES), [])

    def test_document_folder_test_is_exempt(self):
        # Catches: test_skills.py (tests the skills/ documents) forced to mirror a module.
        self.assertEqual(mirror.expected_sources("omi-squad/tests/test_skills.py", "plugin", PACKAGES), [])

    def test_picks_package_of_the_tests_own_plugin(self):
        # Catches (review L26-32): a repo-wide map giving omi-squad tests the omi_board base.
        self.assertEqual(
            mirror.expected_sources("omi-squad/tests/pipeline/use_cases/test_gate.py", "plugin", MULTI),
            ["omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py"])
        self.assertEqual(
            mirror.expected_sources("omi-board/tests/web/items/model/item.test.mjs", "plugin", MULTI),
            ["omi-board/scripts/omi_board/web/items/model/item.js"])

    def test_two_packages_give_every_candidate(self):
        # Catches (OMI-319): with harness + omi_squad, only the first package was offered,
        # so omi_squad tests were mirrored to scripts/harness/ and refused.
        want = ["omi-squad/scripts/harness/pipeline/use_cases/gate.py",
                "omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py"]
        self.assertEqual(
            mirror.expected_sources("omi-squad/tests/pipeline/use_cases/test_gate.py", "plugin", TWO), want)
        self.assertEqual(
            mirror.expected_sources("omi-squad/tests/web/items/model/item.test.mjs", "plugin", TWO),
            ["omi-squad/scripts/harness/web/items/model/item.js",
             "omi-squad/scripts/omi_squad/web/items/model/item.js"])

    def test_python_stack(self):
        # Catches: python src/<pkg>/features/... mirror not resolved.
        self.assertEqual(
            mirror.expected_sources("tests/orders/use_cases/test_place.py", "python", {"app": "src/app"}),
            ["src/app/features/orders/use_cases/place.py"])

    def test_top_level_test_also_proposes_the_entry_script(self):
        # Catches (OMI-325): a top-level test of an entry script (tests/test_omi_new.py)
        # mirrored only to <pkg>/omi_new.py, so every entry script's test was refused.
        self.assertIn("omi-skills/scripts/omi_new.py",
                      mirror.expected_sources("omi-skills/tests/test_omi_new.py", "plugin", PACKAGES))
        self.assertIn("omi-squad/scripts/hub.py",
                      mirror.expected_sources("omi-squad/tests/test_hub.py", "plugin", PACKAGES))
        # No package known yet (a brand-new plugin): the entry script is still proposed.
        self.assertEqual(mirror.expected_sources("omi-skills/tests/test_omi_new.py", "plugin", {}),
                         ["omi-skills/scripts/omi_new.py"])
        # A layered test does not gain an entry-script candidate.
        layered = mirror.expected_sources("omi-squad/tests/pipeline/use_cases/test_gate.py", "plugin", PACKAGES)
        self.assertEqual(layered, ["omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py"])

    def test_python_shared_and_entry(self):
        # Catches (review L58-66): tests/shared/... forced under features/, entry likewise.
        pkgs = {"app": "src/app"}
        self.assertEqual(mirror.expected_sources("tests/shared/adapters/test_db.py", "python", pkgs),
                         ["src/app/shared/adapters/db.py"])
        self.assertEqual(mirror.expected_sources("tests/entry/test_cli.py", "python", pkgs),
                         ["src/app/entry/cli.py"])


class ExpectedTest(unittest.TestCase):
    def test_sources_needing_no_test(self):
        self.assertEqual(mirror.NO_TEST_SOURCES, {"__init__.py", "ports.py"})

    def test_plugin_is_inverse_of_expected_sources(self):
        # Catches: expected_test not inverting expected_sources for the plugin stack.
        src = "omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py"
        self.assertEqual(mirror.expected_test(src, "plugin", PACKAGES),
                         "omi-squad/tests/pipeline/use_cases/test_gate.py")
        self.assertEqual(
            mirror.expected_sources(mirror.expected_test(src, "plugin", PACKAGES), "plugin", PACKAGES),
            [src])
        self.assertIn(
            src,
            mirror.expected_sources(mirror.expected_test(src, "plugin", PACKAGES), "plugin", TWO))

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
        pkgs = {"app": "src/app"}
        self.assertEqual(mirror.expected_test("src/app/features/orders/domain/order.py", "python", pkgs),
                         "tests/orders/domain/test_order.py")
        self.assertEqual(mirror.expected_test("src/app/shared/adapters/db.py", "python", pkgs),
                         "tests/shared/adapters/test_db.py")
        self.assertEqual(mirror.expected_test("src/app/entry/cli.py", "python", pkgs),
                         "tests/entry/test_cli.py")

    def test_entry_script_is_inverse_of_top_level_test(self):
        # Catches (OMI-325): expected_test for <plugin>/scripts/x.py not giving
        # <plugin>/tests/test_x.py, so mirror_fix renamed a test onto itself.
        entry = "omi-skills/scripts/omi_new.py"
        self.assertEqual(mirror.expected_test(entry, "plugin", PACKAGES),
                         "omi-skills/tests/test_omi_new.py")
        self.assertIn(entry, mirror.expected_sources(mirror.expected_test(entry, "plugin", PACKAGES),
                                                     "plugin", PACKAGES))

    def test_js_round_trip(self):
        # Catches (fix-1 ruling): JS mirror keeps plugin+package prefix like Python does.
        pkgs = {"omi_board": "omi-board/scripts/omi_board"}
        src = "omi-board/scripts/omi_board/web/items/model/item.js"
        test = "omi-board/tests/web/items/model/item.test.mjs"
        self.assertEqual(mirror.expected_sources(test, "plugin", pkgs), [src])
        self.assertEqual(mirror.expected_test(src, "plugin", pkgs), test)
        self.assertEqual(mirror.expected_sources(mirror.expected_test(src, "plugin", pkgs), "plugin", pkgs), [src])


if __name__ == "__main__":
    unittest.main()
