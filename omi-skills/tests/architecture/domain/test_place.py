"""place.place_of / module_place: where a path or module sits (package, feature, layer)."""
import dataclasses
import unittest

import helpers  # noqa: F401  (puts scripts/ on sys.path)

from omi_skills.architecture.domain import place
from omi_skills.architecture.domain.place import Place


class PlaceOfPlugin(unittest.TestCase):
    def test_feature_layer(self):
        # Catches: a layered feature file read as flat or under the wrong feature.
        self.assertEqual(
            place.place_of("omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py", "plugin"),
            Place("omi_squad", "pipeline", "use_cases"))

    def test_ports_file_is_a_layer(self):
        # Catches: ports.py next to domain/use_cases treated as a flat feature file.
        self.assertEqual(
            place.place_of("omi-squad/scripts/omi_squad/pipeline/ports.py", "plugin"),
            Place("omi_squad", "pipeline", "ports"))
        self.assertEqual(
            place.place_of("omi-squad/scripts/omi_squad/pipeline/domain/findings.py", "plugin"),
            Place("omi_squad", "pipeline", "domain"))
        self.assertEqual(
            place.place_of("omi-squad/scripts/omi_squad/pipeline/adapters/git.py", "plugin"),
            Place("omi_squad", "pipeline", "adapters"))

    def test_shared_has_no_feature(self):
        # Catches: shared/ read as a feature named "shared".
        self.assertEqual(
            place.place_of("omi-squad/scripts/omi_squad/shared/adapters/docker.py", "plugin"),
            Place("omi_squad", None, "adapters"))
        self.assertEqual(
            place.place_of("omi-squad/scripts/omi_squad/shared/domain/rules.py", "plugin"),
            Place("omi_squad", None, "domain"))

    def test_entry_has_no_feature(self):
        # Catches: entry/cli/run.py read as feature "entry" in layer "cli", or as flat.
        got = place.place_of("omi-squad/scripts/omi_squad/entry/cli/run.py", "plugin")
        self.assertEqual(got, Place("omi_squad", None, "entry"))

    def test_flat_feature_files_have_no_layer(self):
        # Catches: the flat rule (Task 4) unable to spot pipeline.py / pipeline/helpers.py.
        self.assertEqual(place.place_of("omi-squad/scripts/omi_squad/pipeline.py", "plugin"),
                         Place("omi_squad", "pipeline", None))
        got = place.place_of("omi-squad/scripts/omi_squad/pipeline/helpers.py", "plugin")
        self.assertEqual(got, Place("omi_squad", "pipeline", None))
        self.assertIsNone(got.layer)

    def test_outside_a_package_is_none(self):
        # Catches: tests/docs/entry scripts (no package) flagged by the flat/layers rules.
        for rel in ("omi-squad/tests/test_x.py",
                    "omi-squad/tests/pipeline/use_cases/test_gate.py",
                    "docs/guide.py",
                    "omi-skills/scripts/omi-check.py"):
            with self.subTest(rel=rel):
                self.assertIsNone(place.place_of(rel, "plugin"))

    def test_package_root_files(self):
        # Catches: allowed __init__/__main__ at the package root read as a feature file.
        for name in ("__init__.py", "__main__.py"):
            with self.subTest(name=name):
                self.assertEqual(place.place_of(f"omi-squad/scripts/omi_squad/{name}", "plugin"),
                                 Place("omi_squad", None, None))

    def test_app_relative_plugin_path(self):
        # Catches: only project-relative paths recognised, app-relative (Task 4 walk) missed.
        self.assertEqual(place.place_of("scripts/omi_squad/pipeline/use_cases/gate.py", "plugin"),
                         Place("omi_squad", "pipeline", "use_cases"))

    def test_script_dirs_of_gives_project_paths(self):
        # Catches (fix-2 #4): script folders recorded by bare name, so jobs/ under one
        # plugin was confused with jobs/ under another.
        rels = ["omi-squad/scripts/jobs/gate_job.py",
                "omi-board/scripts/jobs/x.py",
                "omi-squad/scripts/omi_squad/__init__.py",
                "scripts/pkg/__init__.py",
                "scripts/run.py"]
        self.assertEqual(place.script_dirs_of(rels),
                         {"omi-squad/scripts/jobs", "omi-board/scripts/jobs",
                          "omi-squad/scripts/omi_squad", "scripts/pkg"})

    def test_script_folder_without_init_is_not_a_package(self):
        # Catches (OMI-319): scripts/jobs/ (entry scripts run by path, no __init__.py)
        # read as package `jobs`, so scripts/jobs/gate_job.py was reported flat.
        self.assertEqual(place.packages_of(["scripts/jobs/gate_job.py"]), set())
        self.assertEqual(place.packages_of(["scripts/jobs/gate_job.py", "scripts/pkg/__init__.py"]),
                         {"pkg"})
        for rel in ("omi-squad/scripts/jobs/gate_job.py",
                    "scripts/jobs/gate_job.py"):
            with self.subTest(rel=rel):
                self.assertIsNone(place.place_of(rel, "plugin", {"pkg"}))


class PlaceOfPythonAndJs(unittest.TestCase):
    def test_python_stack_features(self):
        # Catches: src/<pkg>/features/<feature>/<layer>/ read wrong under stack python.
        self.assertEqual(place.place_of("src/app/features/orders/domain/order.py", "python"),
                         Place("app", "orders", "domain"))
        self.assertEqual(place.place_of("src/app/features/orders/use_cases/place.py", "python"),
                         Place("app", "orders", "use_cases"))
        self.assertEqual(place.place_of("src/app/features/orders/ports.py", "python"),
                         Place("app", "orders", "ports"))
        self.assertEqual(place.place_of("src/app/features/orders/order.py", "python"),
                         Place("app", "orders", None))
        self.assertEqual(place.place_of("src/app/features/billing.py", "python"),
                         Place("app", "billing", None))
        self.assertEqual(place.place_of("src/app/shared/adapters/db.py", "python"),
                         Place("app", None, "adapters"))
        self.assertEqual(place.place_of("src/app/entry/cli/run.py", "python"),
                         Place("app", None, "entry"))

    def test_js_web_layers(self):
        # Catches: web/<feature>/<layer>/x.js (and web/main.js entry) misread as flat.
        base = "omi-board/scripts/omi_board/web/items"
        self.assertEqual(place.place_of(f"{base}/model/item.js", "plugin"),
                         Place("omi_board", "items", "model"))
        self.assertEqual(place.place_of(f"{base}/use-cases/list.js", "plugin"),
                         Place("omi_board", "items", "use-cases"))
        self.assertEqual(place.place_of(f"{base}/api/client.js", "plugin"),
                         Place("omi_board", "items", "api"))
        self.assertEqual(place.place_of(f"{base}/components/list.js", "plugin"),
                         Place("omi_board", "items", "components"))

    def test_js_entry(self):
        # Catches: web/main.js not recognised as the entry layer.
        got = place.place_of("omi-board/scripts/omi_board/web/main.js", "plugin")
        self.assertEqual(got, Place("omi_board", None, "entry"))


class ModulePlace(unittest.TestCase):
    PACKAGES = {"omi_squad": "omi-squad/scripts/omi_squad"}

    def test_dotted_module_to_place(self):
        # Catches: imports of layered modules resolved to the wrong place (layers rule).
        self.assertEqual(place.module_place("omi_squad.pipeline.use_cases.gate", self.PACKAGES, "plugin"),
                         Place("omi_squad", "pipeline", "use_cases"))
        self.assertEqual(place.module_place("omi_squad.pipeline.ports", self.PACKAGES, "plugin"),
                         Place("omi_squad", "pipeline", "ports"))
        self.assertEqual(place.module_place("omi_squad.shared.adapters.docker", self.PACKAGES, "plugin"),
                         Place("omi_squad", None, "adapters"))
        self.assertEqual(place.module_place("omi_squad.pipeline", self.PACKAGES, "plugin"),
                         Place("omi_squad", "pipeline", None))
        self.assertEqual(place.module_place("omi_squad", self.PACKAGES, "plugin"),
                         Place("omi_squad", None, None))

    def test_module_naming_a_layer_package(self):
        # Catches: `from omi_squad.quality.use_cases import gate` -> layer None, missing the rule.
        self.assertEqual(place.module_place("omi_squad.quality.use_cases", self.PACKAGES, "plugin"),
                         Place("omi_squad", "quality", "use_cases"))
        self.assertEqual(place.module_place("omi_squad.shared.adapters", self.PACKAGES, "plugin"),
                         Place("omi_squad", None, "adapters"))
        self.assertEqual(place.module_place("omi_squad.pipeline.domain", self.PACKAGES, "plugin"),
                         Place("omi_squad", "pipeline", "domain"))

    def test_python_stack_module(self):
        # Catches: src/<pkg>/features/... modules unresolved under stack python.
        self.assertEqual(
            place.module_place("app.features.orders.domain.order", {"app": "src/app"}, "python"),
            Place("app", "orders", "domain"))

    def test_stdlib_and_third_party_are_none(self):
        # Catches: subprocess/os treated as an internal place, hiding an I/O violation.
        for module in ("os.path", "subprocess", "dataclasses", "requests"):
            with self.subTest(module=module):
                self.assertIsNone(place.module_place(module, self.PACKAGES, "plugin"))

    def test_place_is_frozen(self):
        # Catches: a Place mutated after being computed (shared places in a check run).
        p = Place("omi_squad", "pipeline", "domain")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            p.layer = "adapters"


if __name__ == "__main__":
    unittest.main()
