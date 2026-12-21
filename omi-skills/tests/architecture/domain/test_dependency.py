"""dependency.problem: the Clean Architecture dependency rule (task Step 1 cases)."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.domain import dependency
from omi_skills.architecture.domain.place import Place

DOMAIN = Place("omi_squad", "pipeline", "domain")
USE_CASES = Place("omi_squad", "pipeline", "use_cases")
PORTS = Place("omi_squad", "pipeline", "ports")
ADAPTERS = Place("omi_squad", "pipeline", "adapters")
ENTRY = Place("omi_squad", None, "entry")
SHARED_DOMAIN = Place("omi_squad", None, "domain")
SHARED_ADAPTERS = Place("omi_squad", None, "adapters")

QUALITY_DOMAIN = Place("omi_squad", "quality", "domain")
QUALITY_USE_CASES = Place("omi_squad", "quality", "use_cases")
QUALITY_PORTS = Place("omi_squad", "quality", "ports")
QUALITY_ADAPTERS = Place("omi_squad", "quality", "adapters")

JS_MODEL = Place("omi_board", "items", "model")
JS_USE_CASES = Place("omi_board", "items", "use-cases")
JS_API = Place("omi_board", "items", "api")
JS_COMPONENTS = Place("omi_board", "items", "components")


def problem(src, module, dst=None):
    return dependency.problem(src, module, dst)


class DomainRule(unittest.TestCase):
    def test_domain_imports_io_is_a_problem(self):
        # Catches: domain doing I/O (subprocess/os) slipping past the purity rule.
        self.assertEqual(problem(DOMAIN, "subprocess"), "domain imports subprocess (I/O)")
        self.assertEqual(problem(DOMAIN, "os.path"), "domain imports os.path (I/O)")
        self.assertEqual(problem(DOMAIN, "os"), "domain imports os (I/O)")

    def test_domain_imports_pure_stdlib_is_ok(self):
        # Catches: every stdlib import banned in domain, breaking pure rules code.
        for module in ("dataclasses", "re", "typing", "pathlib.PurePosixPath"):
            with self.subTest(module=module):
                self.assertIsNone(problem(DOMAIN, module))

    def test_domain_imports_own_domain_is_ok(self):
        # Catches: domain importing its own layer (domain -> domain) flagged.
        self.assertIsNone(problem(DOMAIN, "omi_squad.pipeline.domain.findings", DOMAIN))


class PathIoRule(unittest.TestCase):
    def test_pathlib_concrete_glob_and_io_imports_are_io(self):
        # Catches: Path I/O imported into domain/use_cases (OMI-306, OMI-309).
        for module in ("pathlib.Path", "pathlib.PosixPath", "pathlib.WindowsPath", "pathlib", "glob", "io"):
            for layer in (DOMAIN, USE_CASES):
                with self.subTest(module=module, layer=layer.layer):
                    self.assertEqual(problem(layer, module), f"{layer.layer} imports {module} (I/O)")

    def test_pure_paths_are_not_io(self):
        # Catches: PurePath flavours banned though they touch no file.
        for module in ("pathlib.PurePath", "pathlib.PurePosixPath", "pathlib.PureWindowsPath"):
            with self.subTest(module=module):
                self.assertIsNone(problem(USE_CASES, module))

    def test_io_call_problem(self):
        # Catches: a path method or builtin open in domain/use_cases passing; a port call failing.
        call = dependency.IoCall
        self.assertEqual(dependency.io_call_problem(USE_CASES, call(3, "read_text", False)),
                         "use_cases does file I/O (read_text)")
        self.assertEqual(dependency.io_call_problem(DOMAIN, call(3, "open", False)),
                         "domain does file I/O (open)")
        self.assertIsNone(dependency.io_call_problem(USE_CASES, call(3, "exists", True)))
        self.assertIsNone(dependency.io_call_problem(USE_CASES, call(3, "open", True)))
        self.assertIsNone(dependency.io_call_problem(USE_CASES, call(3, "replace", False)))
        self.assertIsNone(dependency.io_call_problem(ADAPTERS, call(3, "read_text", False)))


class UseCasesRule(unittest.TestCase):
    def test_use_cases_imports_io_is_a_problem(self):
        # Catches: a use case reaching os/subprocess directly instead of via a port.
        self.assertEqual(problem(USE_CASES, "subprocess"), "use_cases imports subprocess (I/O)")

    def test_use_cases_imports_own_domain_is_ok(self):
        # Catches: the normal use_cases -> own domain flow blocked.
        self.assertIsNone(problem(USE_CASES, "omi_squad.pipeline.domain.findings", DOMAIN))

    def test_use_cases_imports_own_adapters_is_a_problem(self):
        # Catches: use_cases building/calling its own adapters directly (no DIP).
        self.assertEqual(problem(USE_CASES, "omi_squad.pipeline.adapters.git", ADAPTERS),
                         "use_cases imports adapters")

    def test_ports_layer_may_not_import_use_cases_adapters_or_entry(self):
        # Catches (OMI-325): PY_RULES["ports"] empty, so a ports.py importing its own
        # use_cases/adapters/entry (and thereby their I/O) passed the layers rule.
        for dst, module in ((USE_CASES, "omi_squad.pipeline.use_cases.gate"),
                            (ADAPTERS, "omi_squad.pipeline.adapters.git"),
                            (ENTRY, "omi_squad.entry.cli.run")):
            with self.subTest(module=module):
                self.assertEqual(problem(PORTS, module, dst),
                                 f"ports imports {dst.layer}")
        # Allowed: ports referencing domain (pure data) and pure stdlib signatures.
        self.assertIsNone(problem(PORTS, "omi_squad.pipeline.domain.findings", DOMAIN))
        self.assertIsNone(problem(PORTS, "typing"))

    def test_use_cases_imports_other_feature_ports_is_ok(self):
        # Catches: a feature's port interface (allowed cross-feature) flagged.
        self.assertIsNone(problem(USE_CASES, "omi_squad.quality.ports", QUALITY_PORTS))


class CrossFeatureRule(unittest.TestCase):
    def test_other_feature_use_cases_is_a_problem(self):
        # Catches: pipeline using quality's use cases (feature coupling).
        self.assertEqual(problem(USE_CASES, "omi_squad.quality.use_cases.review", QUALITY_USE_CASES),
                         "pipeline imports quality.use_cases")

    def test_other_feature_adapters_is_a_problem(self):
        # Catches: pipeline using quality's adapters directly.
        self.assertEqual(problem(USE_CASES, "omi_squad.quality.adapters.git", QUALITY_ADAPTERS),
                         "pipeline imports quality.adapters")

    def test_other_feature_domain_is_ok(self):
        # Catches: allowed cross-feature domain reuse flagged.
        self.assertIsNone(problem(USE_CASES, "omi_squad.quality.domain.rules", QUALITY_DOMAIN))

    def test_shared_domain_is_ok_but_shared_adapters_is_not_for_use_cases(self):
        # Catches (fix-1 ruling): use_cases imports only domain+ports, shared adapters included.
        self.assertIsNone(problem(USE_CASES, "omi_squad.shared.domain.rules", SHARED_DOMAIN))
        self.assertEqual(problem(USE_CASES, "omi_squad.shared.adapters.docker", SHARED_ADAPTERS),
                         "use_cases imports adapters")
        self.assertIsNone(problem(DOMAIN, "omi_squad.shared.domain.rules", SHARED_DOMAIN))


class OtherPackageRule(unittest.TestCase):
    OTHER_USE_CASES = Place("omi_skills", "setup", "use_cases")

    def test_adapter_may_import_another_packages_use_case(self):
        # Catches (OMI-428): another package's import judged by the cross-feature rule when
        # the app covers both packages, but passing when it does not.
        src = Place("omi_squad", "workspace", "adapters")
        self.assertIsNone(problem(src, "omi_skills.setup.use_cases.detect", self.OTHER_USE_CASES))

    def test_use_case_may_not_import_another_package(self):
        # Catches: a use case coupled to another package instead of going through a port.
        src = Place("omi_squad", "workspace", "use_cases")
        self.assertEqual(problem(src, "omi_skills.setup.use_cases.detect", self.OTHER_USE_CASES),
                         "use_cases imports omi_skills (another package; go through a port)")

    def test_use_case_may_import_another_packages_domain(self):
        # Catches: another package's domain banned though another feature's domain is allowed.
        src = Place("omi_squad", "workspace", "use_cases")
        dst = Place("omi_skills", "setup", "domain")
        self.assertIsNone(problem(src, "omi_skills.setup.domain.x", dst))

    def test_use_case_may_import_another_packages_ports(self):
        # Catches: another package's ports banned though another feature's ports are allowed.
        src = Place("omi_squad", "workspace", "use_cases")
        dst = Place("omi_skills", "setup", "ports")
        self.assertIsNone(problem(src, "omi_skills.setup.ports", dst))

    def test_same_package_cross_feature_still_flagged(self):
        # Catches: the other-package exemption swallowing the cross-feature rule.
        src = Place("omi_squad", "workspace", "adapters")
        dst = Place("omi_squad", "setup", "adapters")
        self.assertEqual(problem(src, "omi_squad.setup.adapters.x", dst),
                         "workspace imports setup.adapters")


class AdaptersAndEntryRule(unittest.TestCase):
    def test_adapters_imports_entry_is_a_problem(self):
        # Catches: an adapter wired to the CLI/entry instead of implementing a port.
        self.assertEqual(problem(ADAPTERS, "omi_squad.entry.cli.run", ENTRY),
                         "adapters imports entry")

    def test_entry_imports_anything_is_ok(self):
        # Catches: entry (wiring) blocked from importing adapters/use_cases/domain.
        for dst, module in ((ADAPTERS, "omi_squad.pipeline.adapters.git"),
                            (USE_CASES, "omi_squad.pipeline.use_cases.gate"),
                            (None, "subprocess")):
            with self.subTest(module=module):
                self.assertIsNone(problem(ENTRY, module, dst))


class JsRule(unittest.TestCase):
    def test_components_imports_api_is_a_problem(self):
        # Catches: a UI component calling the API layer directly (skips use-cases).
        self.assertEqual(problem(JS_COMPONENTS, "../api/client", JS_API),
                         "components imports api")

    def test_use_cases_imports_api_is_ok(self):
        # Catches: the JS use-cases -> api flow (its port) blocked.
        self.assertIsNone(problem(JS_USE_CASES, "../api/client", JS_API))

    def test_js_io_modules_are_a_problem_in_model_and_use_cases(self):
        # Catches (fix-1 ruling): JS fs / node:child_process checked against the Python list.
        self.assertEqual(problem(JS_MODEL, "fs"), "model imports fs (I/O)")
        self.assertEqual(problem(JS_MODEL, "node:fs"), "model imports node:fs (I/O)")
        self.assertEqual(problem(JS_USE_CASES, "child_process"), "use-cases imports child_process (I/O)")
        self.assertEqual(problem(JS_USE_CASES, "node:child_process"), "use-cases imports node:child_process (I/O)")
        self.assertEqual(problem(JS_MODEL, "fs/promises"), "model imports fs/promises (I/O)")
        self.assertEqual(problem(JS_USE_CASES, "child_process/x"), "use-cases imports child_process/x (I/O)")
        self.assertEqual(problem(JS_USE_CASES, "https"), "use-cases imports https (I/O)")
        self.assertIsNone(problem(JS_MODEL, "lodash"))

    def test_model_imports_anything_internal_is_checked(self):
        # Catches: JS model (domain equivalent) importing components/api unflagged.
        self.assertEqual(problem(JS_MODEL, "../components/List", JS_COMPONENTS),
                         "model imports components")

    def test_cross_feature_api_is_a_problem(self):
        # Catches (OMI-319): feature a's use-cases importing feature b's api — the
        # cross-feature ban covered use_cases/adapters but not the JS api equivalent.
        a = Place("omi_board", "a", "use-cases")
        b_api = Place("omi_board", "b", "api")
        b_model = Place("omi_board", "b", "model")
        self.assertEqual(problem(a, "web/b/api/y.js", b_api), "a imports b.api")
        self.assertIsNone(problem(a, "web/b/model/y.js", b_model))


class PrivateImportRule(unittest.TestCase):
    SRC = Place("pkg", "feat", "use_cases")
    DST_USE_CASES = Place("pkg", "feat", "use_cases")
    DST_DOMAIN = Place("pkg", "feat", "domain")

    def private_problem(self, src, src_module, imported, dst):
        return dependency.private_import_problem(src, src_module, imported, dst)

    def test_use_case_importing_private_use_case_name_is_a_problem(self):
        # Catches: a use case reaching into a sibling use case's private helper.
        self.assertEqual(
            self.private_problem(self.SRC, "pkg.feat.use_cases.review",
                                 "pkg.feat.use_cases.gate._stop_gate", self.DST_USE_CASES),
            "use_cases imports private _stop_gate from pkg.feat.use_cases.gate")

    def test_private_name_from_domain_is_ok(self):
        # Catches: private domain helpers (allowed) flagged like private use-case ones.
        self.assertIsNone(
            self.private_problem(self.SRC, "pkg.feat.use_cases.review",
                                 "pkg.feat.domain.findings._slug", self.DST_DOMAIN))

    def test_dunder_name_is_ok(self):
        # Catches: a dunder name (starts with two underscores) treated as private.
        self.assertIsNone(
            self.private_problem(self.SRC, "pkg.feat.use_cases.review",
                                 "pkg.feat.use_cases.gate.__helper__", self.DST_USE_CASES))

    def test_entry_importing_private_use_case_name_is_ok(self):
        # Catches: entry wiring flagged though only use_cases files are restricted.
        self.assertIsNone(
            self.private_problem(ENTRY, "pkg.entry.cli.run",
                                 "pkg.feat.use_cases.gate._stop_gate", self.DST_USE_CASES))

    def test_own_module_private_name_is_ok(self):
        # Catches: a module importing its own private name flagged as cross-module.
        self.assertIsNone(
            self.private_problem(self.SRC, "pkg.feat.use_cases.gate",
                                 "pkg.feat.use_cases.gate._stop_gate", self.DST_USE_CASES))


if __name__ == "__main__":
    unittest.main()
