"""check_tree: layers/flat/mirror/sections rules over a fixture project (stack plugin)."""
import tempfile
import unittest

import helpers  # noqa: F401
from helpers import make_project

from omi_check.config import ConfigError, load_config
from omi_check.architecture.use_cases.check_tree import check_tree

APP = "plug"
PKG = "scripts/pkg"
ARCH = {"architecture": True}


def violations(files, arch_marker):
    """(cfg, [Violation]) for a plugin app `plug` with the given app-relative files."""
    tmp = tempfile.mkdtemp()
    config = {"apps": [{"path": APP, "stack": "plugin"}]}
    if arch_marker is not None:
        config["architecture"] = arch_marker
    root = make_project(tmp, config, {f"{APP}/{rel}": text for rel, text in files.items()})
    cfg = load_config(root)
    return cfg, check_tree(cfg)


def rules(vs):
    return [(v.rule, v.path, v.line) for v in vs]


CLEAN = {
    f"{PKG}/__init__.py": "",
    f"{PKG}/pipeline/__init__.py": "",
    f"{PKG}/pipeline/domain/__init__.py": "",
    f"{PKG}/pipeline/domain/findings.py": "import dataclasses\n",
    f"{PKG}/pipeline/use_cases/__init__.py": "",
    f"{PKG}/pipeline/use_cases/gate.py": "from ..domain.findings import Finding\n",
    f"{PKG}/pipeline/ports.py": "from typing import Protocol\nclass Gate(Protocol): ...\n",
    f"{PKG}/pipeline/adapters/__init__.py": "",
    f"{PKG}/pipeline/adapters/git.py": "import subprocess\n",
    f"{PKG}/shared/__init__.py": "",
    f"{PKG}/shared/domain/__init__.py": "",
    f"{PKG}/shared/domain/rules.py": "import re\n",
    f"{PKG}/shared/adapters/__init__.py": "",
    f"{PKG}/shared/adapters/docker.py": "import subprocess\n",
    f"{PKG}/entry/__init__.py": "",
    f"{PKG}/entry/cli/__init__.py": "",
    f"{PKG}/entry/cli/run.py": "import subprocess\nfrom pkg.pipeline.use_cases.gate import run\n",
    f"tests/pipeline/domain/test_findings.py": "from pkg.pipeline.domain.findings import Finding\n",
    f"tests/pipeline/use_cases/test_gate.py": "from pkg.pipeline.use_cases.gate import run\n",
    f"tests/pipeline/adapters/test_git.py": "",
    f"tests/shared/domain/test_rules.py": "",
    f"tests/shared/adapters/test_docker.py": "",
    f"tests/entry/cli/test_run.py": "from pkg.entry.cli.run import main\n",
    f"tests/helpers.py": "",
    f"tests/conftest.py": "",
    f"tests/test_skills.py": "",
}


class CheckTree(unittest.TestCase):
    def test_clean_tree_has_no_violations(self):
        # Catches: a correctly layered feature + shared + entry + mirrored tests flagged.
        _, vs = violations(CLEAN, True)
        self.assertEqual(vs, [])

    def test_flat_feature_file(self):
        # Catches: pkg/pipeline.py (a feature as one flat file) passing rule 3.
        _, vs = violations({**CLEAN, f"{PKG}/pipeline.py": ""}, True)
        flat = [v for v in vs if v.rule == "flat"]
        self.assertEqual(len(flat), 1)
        self.assertEqual(flat[0].path, f"{APP}/{PKG}/pipeline.py")
        self.assertIn("pipeline/{domain,use_cases,adapters}/", flat[0].fix)

    def test_layers_domain_imports_io(self):
        # Catches: domain importing subprocess escaping rule 2 (line must be the import's).
        files = {**CLEAN, f"{PKG}/pipeline/domain/findings.py": "# header\nimport subprocess\n"}
        _, vs = violations(files, True)
        layers = [v for v in vs if v.rule == "layers"]
        self.assertEqual(len(layers), 1)
        self.assertEqual(layers[0].path, f"{APP}/{PKG}/pipeline/domain/findings.py")
        self.assertEqual(layers[0].line, 2)

    def test_layers_use_cases_imports_adapters(self):
        # Catches: use_cases reaching its own adapters (`..adapters.git`) instead of ports.
        files = {**CLEAN, f"{PKG}/pipeline/use_cases/gate.py": "from ..adapters.git import run_git\n"}
        _, vs = violations(files, True)
        layers = [v for v in vs if v.rule == "layers"]
        self.assertEqual(len(layers), 1)
        self.assertEqual((layers[0].path, layers[0].line), (f"{APP}/{PKG}/pipeline/use_cases/gate.py", 1))

    def test_layers_from_import_multi_member_is_one_violation(self):
        # Catches (F-72): `from os import path, sep, getcwd` reported 1+N times on one line.
        files = {**CLEAN, f"{PKG}/pipeline/domain/findings.py": "from os import path, sep, getcwd\n"}
        _, vs = violations(files, True)
        layers = [v for v in vs if v.rule == "layers"]
        self.assertEqual(len(layers), 1)
        self.assertEqual(layers[0].line, 1)

    def test_layers_from_import_of_adapter_members_is_one_violation(self):
        # Catches (F-72): `from ...adapters.git import Git, run` reported per member.
        files = {**CLEAN,
                 f"{PKG}/pipeline/domain/findings.py": "from pkg.pipeline.adapters.git import Git, run\n"}
        _, vs = violations(files, True)
        layers = [v for v in vs if v.rule == "layers"]
        self.assertEqual(len(layers), 1)

    def test_mirror_unmirrored_test(self):
        # Catches: tests/test_misc.py accepted although no misc source module exists (rule 4).
        _, vs = violations({**CLEAN, "tests/test_misc.py": ""}, True)
        mirror = [v for v in vs if v.rule == "mirror"]
        self.assertEqual(len(mirror), 1)
        self.assertEqual(mirror[0].path, f"{APP}/tests/test_misc.py")
        self.assertEqual(mirror[0].fix, "test one module per file")

    def test_mirror_fix_names_expected_test_of_existing_module(self):
        # Catches: a stray test not told where its module's mirrored test belongs.
        _, vs = violations({**CLEAN, "tests/test_findings.py": ""}, True)
        mirror = [v for v in vs if v.rule == "mirror"]
        self.assertEqual(len(mirror), 1)
        self.assertEqual(mirror[0].fix,
                         f"rename to {APP}/tests/pipeline/domain/test_findings.py")

    def test_sections_divider(self):
        # Catches: a `# ---- gate` divider inside a layered file escaping rule 5, per line.
        files = {**CLEAN, f"{PKG}/pipeline/domain/findings.py": "x = 1\n# ---- gate\n# ---- review\ny = 2\n"}
        _, vs = violations(files, True)
        sections = [v for v in vs if v.rule == "sections"]
        self.assertEqual([(v.line) for v in sections], [2, 3])
        self.assertEqual(sections[0].fix, "split the file at each divider")

    def test_check_tree_itself_does_not_gate_on_flag(self):
        # Catches: check_tree silently returning [] when called directly on a bad tree.
        # (The flag gates in cli.run_check; check_tree(cfg) checks whatever cfg it is given.)
        bad = {**CLEAN, f"{PKG}/pipeline.py": ""}
        _, vs = violations(bad, False)
        self.assertEqual(len([v for v in vs if v.rule == "flat"]), 1)

    def test_run_check_gates_on_architecture_flag(self):
        # Catches: cli.run_check adding architecture violations while the flag is off.
        from omi_check import cli
        from pathlib import Path
        bad = {**CLEAN,
               f"{PKG}/pipeline.py": "",
               f"{PKG}/pipeline/domain/findings.py": "import subprocess\n"}
        for marker in (False, None):
            with self.subTest(marker=marker):
                tmp = tempfile.mkdtemp()
                config = {"apps": [{"path": APP, "stack": "plugin"}]}
                if marker is not None:
                    config["architecture"] = marker
                root = make_project(tmp, config, {f"{APP}/{rel}": text for rel, text in bad.items()})
                result = cli.run_check(Path(root))
                self.assertEqual([v for v in result.all
                                  if v.rule in ("layers", "flat", "mirror", "sections")], [])
        tmp = tempfile.mkdtemp()
        root = make_project(tmp, {"apps": [{"path": APP, "stack": "plugin"}], "architecture": True}, {f"{APP}/{rel}": text for rel, text in bad.items()})
        result = cli.run_check(Path(root))
        found_rules = {(v.rule, v.path) for v in result.all}
        self.assertIn(("flat", f"{APP}/{PKG}/pipeline.py"), found_rules)
        self.assertIn(("layers", f"{APP}/{PKG}/pipeline/domain/findings.py"), found_rules)

    def test_exempt_tests_are_not_mirror_violations(self):
        # Catches: helpers/conftest/fake_/fixtures/e2e tests forced to mirror a module.
        files = {**CLEAN,
                 "tests/fixtures/x.py": "",
                 "tests/e2e/test_flow.py": "",
                 "tests/fake_pkg.py": ""}
        _, vs = violations(files, True)
        self.assertEqual([v for v in vs if v.rule == "mirror"], [])

    def test_js_tree_clean_and_layers(self):
        # Catches: JS layers under web/ never walked, or JS imports never checked.
        files = dict(CLEAN)
        files[f"{PKG}/web/__init__.py"] = ""  # not a JS file; ignored by the walk
        files[f"{PKG}/web/items/model/item.js"] = "export const x = 1\n"
        files[f"{PKG}/web/items/components/list.js"] = 'import { x } from "../model/item.js"\n'
        files["tests/web/items/model/item.test.mjs"] = ""
        files["tests/web/items/components/list.test.mjs"] = ""
        _, vs = violations(files, True)
        self.assertEqual(vs, [])

        bad = dict(files)
        bad[f"{PKG}/web/items/model/item.js"] = 'import fs from "fs"\n'
        _, vs = violations(bad, True)
        layers = [v for v in vs if v.rule == "layers"]
        self.assertEqual(len(layers), 1)
        self.assertIn("web/items/model/item.js", layers[0].path)


class ArchitectureConfig(unittest.TestCase):
    def test_non_bool_architecture_is_a_config_error(self):
        # Catches: `"architecture": "yes"` silently truthy instead of naming skills.architecture.
        root = make_project(tempfile.mkdtemp(),
                            {"apps": [{"path": APP, "stack": "plugin"}], "architecture": "yes"},
                            {f"{APP}/{PKG}/__init__.py": ""})
        with self.assertRaises(ConfigError) as cm:
            load_config(root)
        self.assertIn("skills.architecture", str(cm.exception))

    def test_architecture_defaults_false_and_true_reads(self):
        for raw, expected in ((None, False), (True, True), (False, False)):
            with self.subTest(raw=raw):
                config = {"apps": [{"path": APP, "stack": "plugin"}]}
                if raw is not None:
                    config["architecture"] = raw
                root = make_project(tempfile.mkdtemp(), config, {f"{APP}/x.py": ""})
                self.assertIs(load_config(root).architecture, expected)


if __name__ == "__main__":
    unittest.main()
