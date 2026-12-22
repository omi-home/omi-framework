"""layout: the pure path helpers the use cases share (moved out of check_tree)."""
import unittest

import helpers  # noqa: F401  (puts scripts/ on sys.path)

from omi_skills.architecture.domain.layout import (
    CODE_SUFFIXES, flat_fix, is_flat, is_test_file, is_wrapper_file, layers_fix, mirror_fix, misnamed_test,
    packages, wrapper_fix,
)
from omi_skills.architecture.domain.layout import test_stem as stem_of
from omi_skills.architecture.domain.place import Place
from omi_skills.shared.domain.config import App


def app(stack="plugin", path="."):
    return App(path, stack)


class MisnamedTest(unittest.TestCase):
    def test_test_named_file_outside_tests_folder_is_misnamed(self):
        # Catches: a source file called test_*.py (entry/jobs/) the gate would run as a test.
        self.assertTrue(misnamed_test("omi-x/scripts/pkg/entry/jobs/test_counts.py"))

    def test_test_file_under_tests_or_plain_source_is_not(self):
        # Catches: real tests, or ordinary scripts, reported as misnamed.
        self.assertFalse(misnamed_test("omi-x/tests/entry/jobs/test_counts.py"))
        self.assertFalse(misnamed_test("scripts/x/counts.py"))

    def test_code_suffixes(self):
        # Catches: the flat-check suffixes drifting from the walk's.
        self.assertEqual(CODE_SUFFIXES, (".py", ".js", ".mjs"))


class Packages(unittest.TestCase):
    def test_plugin_packages_come_from_init_folders_under_scripts(self):
        # Catches: a scripts/ folder without __init__.py (jobs/) registered as a package.
        rels = [
            "scripts/omi_squad/__init__.py",
            "scripts/omi_squad/pipeline/__init__.py",
            "scripts/jobs/gate_job.py",
            "scripts/omi-check.py",
        ]
        self.assertEqual(packages("plugin", rels), {"omi_squad": "scripts/omi_squad"})

    def test_python_packages_come_from_src(self):
        # Catches: a python app's package missed because its folder is under src/.
        rels = ["src/app/__init__.py", "src/app/features/orders/__init__.py"]
        self.assertEqual(packages("python", rels), {"app": "src/app"})

    def test_no_packages(self):
        self.assertEqual(packages("plugin", ["scripts/run.py"]), {})


class Flat(unittest.TestCase):
    def test_flat_feature_file(self):
        p = Place("omi_squad", "pipeline", None)
        self.assertTrue(is_flat("plugin", "scripts/omi_squad/pipeline.py", p))
        self.assertEqual(flat_fix("scripts/omi_squad/pipeline.py", p),
                         "move into pipeline/{domain,use_cases,adapters}/")

    def test_layered_and_package_root_files_are_not_flat(self):
        self.assertFalse(is_flat("plugin", "scripts/omi_squad/pipeline/domain/x.py",
                                 Place("omi_squad", "pipeline", "domain")))
        self.assertFalse(is_flat("plugin", "scripts/omi_squad/__main__.py",
                                 Place("omi_squad", None, None)))
        self.assertFalse(is_flat("plugin", "scripts/omi_squad/pipeline/__init__.py",
                                 Place("omi_squad", "pipeline", None)))

    def test_shared_and_js_fixes(self):
        self.assertEqual(flat_fix("scripts/omi_squad/shared/x.py", Place("omi_squad", None, None)),
                         "move into shared/{domain,use_cases,adapters}/")
        self.assertEqual(flat_fix("scripts/omi_squad/web/items/helper.js",
                                  Place("omi_squad", "items", None)),
                         "move into items/{model,use-cases,api,components}/")


class TestFiles(unittest.TestCase):
    def test_is_test_file(self):
        self.assertTrue(is_test_file("tests/x/test_gate.py"))
        self.assertTrue(is_test_file("tests/web/i/model/item.test.mjs"))
        self.assertTrue(is_test_file("tests/web/i/model/item.test.js"))
        self.assertFalse(is_test_file("scripts/pkg/pipeline/gate.py"))
        self.assertFalse(is_test_file("tests/helpers.py"))

    def test_test_stem(self):
        self.assertEqual(stem_of("tests/pipeline/use_cases/test_gate.py"), "gate")
        self.assertEqual(stem_of("tests/web/items/model/item.test.mjs"), "item")
        self.assertEqual(stem_of("tests/web/items/model/item.test.js"), "item")
        self.assertEqual(stem_of("scripts/pkg/pipeline.py"), "pipeline")


class MirrorFix(unittest.TestCase):
    def test_single_candidate_names_the_renamed_test(self):
        # Catches: a stray test not told where its module's mirrored test belongs.
        fix = mirror_fix("gate", ["plug/scripts/pkg/pipeline/use_cases/gate.py"],
                         app(path="plug"),
                         {"pkg": "plug/scripts/pkg"})
        self.assertEqual(fix, "rename to plug/tests/pipeline/use_cases/test_gate.py")

    def test_entry_script_candidate_is_not_a_rename_to_itself(self):
        # Catches (OMI-325): a top-level test whose only existing stem module is the
        # entry script it already mirrors (scripts/x.py) told to rename to itself.
        fix = mirror_fix("omi_debt", ["plug/scripts/omi_debt.py"], app(path="plug"),
                         {"pkg": "plug/scripts/pkg"}, "plug/tests/test_omi_debt.py")
        self.assertEqual(fix, "test one module per file")

    def test_no_or_many_candidates_is_generic(self):
        self.assertEqual(mirror_fix("misc", [], app(path="plug"), {}), "test one module per file")
        many = ["a/gate.py", "b/gate.py"]
        self.assertEqual(mirror_fix("gate", many, app(), {}), "test one module per file")


class LayersFix(unittest.TestCase):
    def test_domain_importing_a_layer_points_at_ports(self):
        self.assertEqual(
            layers_fix(Place("pkg", "pipeline", "domain"),
                       Place("pkg", "pipeline", "adapters"), "os", False),
            "depend on domain only; move I/O and cross-layer use behind ports")

    def test_use_cases_importing_a_layer_names_allowed_layers(self):
        self.assertEqual(
            layers_fix(Place("pkg", "pipeline", "use_cases"),
                       Place("pkg", "pipeline", "adapters"), "os", False),
            "depend on use_cases's allowed layers (domain/ports), not adapters")

    def test_another_package_goes_through_a_port(self):
        self.assertEqual(
            layers_fix(Place("omi_squad", "pipeline", "use_cases"),
                       Place("omi_skills", "setup", "use_cases"), "omi_skills.setup.use_cases", False),
            "go through a port in ports.py, implemented in adapters/")

    def test_flat_source_moves_into_a_layer_folder_first(self):
        # Catches (OMI-325): a flat file (layer None, e.g. omi_skills/entry/check_cli.py) told to
        # "depend on None's allowed layers" instead of moving into a layer first.
        self.assertEqual(
            layers_fix(Place("pkg", "cli", None),
                       Place("pkg", "architecture", "adapters"), "os", False),
            "move into a layer folder first")

    def test_io_points_behind_a_port(self):
        self.assertEqual(
            layers_fix(Place("pkg", "pipeline", "domain"), None, "os.path", False),
            "move I/O (os) behind a port in ports.py, implemented in adapters/")
        self.assertEqual(
            layers_fix(Place("pkg", "items", "model"), None, "fs", True),
            "move I/O (fs) behind a port in ports.py, implemented in adapters/")


class Wrapper(unittest.TestCase):
    def test_wrapper_file_is_a_py_directly_in_scripts(self):
        # Catches: a package module or a nested scripts/ subfolder file read as a wrapper.
        self.assertTrue(is_wrapper_file("omi-skills/scripts/omi_debt.py"))
        self.assertFalse(is_wrapper_file("omi-skills/scripts/omi_skills/entry/debt_cli.py"))
        self.assertFalse(is_wrapper_file("omi-squad/scripts/jobs/run.py"))
        self.assertFalse(is_wrapper_file("omi-skills/scripts/readme.md"))

    def test_wrapper_fix_names_entry_module(self):
        self.assertEqual(wrapper_fix(), "move it into an entry/ module and call that module's main")


if __name__ == "__main__":
    unittest.main()
