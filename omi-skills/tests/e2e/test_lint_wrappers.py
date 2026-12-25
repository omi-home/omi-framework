"""The four omi-skills scripts are thin wrappers: same output and exit code as the omi-lint scripts.

Covers each wrapper, a root with a space in its path, `--root=X`, CLAUDE_PROJECT_DIR / cwd
roots, stdin passthrough, and the missing-omi-lint error (exit 2, install command on stderr).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import PLUGIN, SCRIPTS, make_project

REPO = PLUGIN.parent
LINT_SCRIPTS = REPO / "omi-lint" / "scripts"
INSTALL = "claude plugin install omi-lint@omi-framework --scope project"
DB = "database/shop_db/"
CUSTOMERS = ("CREATE TABLE customers (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, "
             "full_name text NOT NULL, created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL);")


def run(script, args, root=None, env_extra=None, cwd=None, stdin=None):
    env = dict(os.environ)
    env.pop("OMI_LINT_DIR", None)
    env.pop("CLAUDE_PROJECT_DIR", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run([sys.executable, str(script), *args], input=stdin, capture_output=True,
                          text=True, encoding="utf-8", env=env, cwd=cwd, timeout=60)


def go_project(tmp):
    root = make_project(tmp, {"apps": [{"path": "api", "stack": "go"}]},
                        {"api/cmd/api/main.go": "package main\n", "api/helpers.go": ""})
    return root


def db_project(tmp):
    return make_project(tmp, {"apps": [{"path": "database/shop_db", "stack": "database", "database": "postgres"}]},
                        {DB + "public/tables/customers.sql": CUSTOMERS, DB + "docs/shared.md": "x"})


class Wrappers(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def assert_same(self, name, args, **kw):
        wrapped = run(SCRIPTS / name, args, **kw)
        direct = run(LINT_SCRIPTS / name, args, **kw)
        self.assertEqual((wrapped.returncode, wrapped.stdout, wrapped.stderr),
                         (direct.returncode, direct.stdout, direct.stderr), name)
        return wrapped

    def test_omi_check_wrapper_matches_moved_script(self):
        # Catches: a wrapper dropping argv, changing the exit code, or mangling output.
        root = go_project(self.tmp / "a")
        got = self.assert_same("omi-check.py", ["--root", str(root)])
        self.assertEqual(got.returncode, 1)
        self.assertIn("[layout]", got.stdout)

    def test_omi_check_wrapper_root_equals_and_spaced_path(self):
        # Catches: `--root=X`, a spaced root, or a → in the output breaking on the way through.
        spaced = self.tmp / "with space"
        root = go_project(spaced)
        got = self.assert_same("omi-check.py", [f"--root={root}"])
        self.assertEqual(got.returncode, 1)
        self.assertIn("[layout]", got.stdout)

    def test_omi_check_wrapper_takes_root_from_env_and_cwd(self):
        # Catches: CLAUDE_PROJECT_DIR / cwd roots ignored, so the wrong project is checked.
        root = go_project(self.tmp / "env")
        got = self.assert_same("omi-check.py", [], env_extra={"CLAUDE_PROJECT_DIR": str(root)})
        self.assertEqual(got.returncode, 1)
        got = self.assert_same("omi-check.py", [], cwd=str(root))
        self.assertEqual(got.returncode, 1)

    def test_db_docs_wrapper_matches_moved_script(self):
        root = db_project(self.tmp / "docs")
        got = self.assert_same("omi_db_docs.py", ["--root", str(root), "--list"])
        self.assertEqual(got.returncode, 0)
        self.assertIn("customers", got.stdout)

    def test_db_entry_wrapper_matches_moved_script(self):
        root = db_project(self.tmp / "entry")
        self.assert_same("omi_db_entry.py", ["--root", str(root), "--check"])
        # --check wrote nothing; the plain run generates schema.sql through the wrapper.
        self.assertFalse((root / DB / "schema.sql").exists())
        wrapped = run(SCRIPTS / "omi_db_entry.py", ["--root", str(root)])
        self.assertEqual(wrapped.returncode, 0)
        self.assertTrue((root / DB / "schema.sql").is_file())
        other = db_project(self.tmp / "entry-direct")
        direct = run(LINT_SCRIPTS / "omi_db_entry.py", ["--root", str(other)])
        self.assertEqual((wrapped.returncode, wrapped.stdout, wrapped.stderr),
                         (direct.returncode, direct.stdout, direct.stderr))

    def test_db_plan_check_wrapper_matches_moved_script(self):
        plan = self.tmp / "plan.sql"
        plan.write_text("ALTER TABLE orders DROP COLUMN note;\n", encoding="utf-8")
        got = self.assert_same("omi_db_plan_check.py", [str(plan)])
        self.assertEqual(got.returncode, 1)
        self.assertIn("DROP COLUMN", got.stdout)
        # stdin passes through untouched (the moved script reads its file argument, not stdin,
        # but the wrapper must not consume or block on it).
        got = self.assert_same("omi_db_plan_check.py", [str(plan)], stdin="ignored\n")
        self.assertEqual(got.returncode, 1)

    def test_wrapper_finds_installed_omi_lint_by_root(self):
        # Catches: `--root=X` (and CLAUDE_PROJECT_DIR) ignored when locating the installed
        # plugin, e.g. from the plugin cache where there is no sibling omi-lint folder.
        root = go_project(self.tmp / "cache ws")
        fake = self.tmp / "fri"
        (fake / "scripts").mkdir(parents=True)
        shutil.copy(SCRIPTS / "omi-check.py", fake / "scripts" / "omi-check.py")
        pkg = fake / "scripts" / "omi_skills" / "shared" / "adapters"
        pkg.mkdir(parents=True)
        for folder in ("", "shared", "shared/adapters"):
            (fake / "scripts" / "omi_skills" / folder / "__init__.py").write_text("", encoding="utf-8")
        shutil.copy(SCRIPTS / "omi_skills" / "shared" / "adapters" / "lint_plugin.py", pkg / "lint_plugin.py")
        home = self.tmp / "home2"
        installed = home / ".claude" / "plugins" / "installed_plugins.json"
        installed.parent.mkdir(parents=True)
        installed.write_text(json.dumps({"version": 2, "plugins": {"omi-lint@omi-framework": [
            {"scope": "project", "projectPath": str(root), "installPath": str(LINT_SCRIPTS.parent)}]}}),
            encoding="utf-8")
        for args, extra in (([f"--root={root}"], {}), ([], {"CLAUDE_PROJECT_DIR": str(root)})):
            with self.subTest(args=args):
                got = subprocess.run([sys.executable, str(fake / "scripts" / "omi-check.py"), *args],
                                     capture_output=True, text=True, encoding="utf-8", timeout=30,
                                     env=dict(os.environ, OMI_LINT_DIR="", HOME=str(home), USERPROFILE=str(home), **extra))
                self.assertEqual(got.returncode, 1, got.stderr)
                self.assertIn("[layout]", got.stdout)

    def test_missing_omi_lint_exits_2_with_install_command(self):
        # Catches: a missing omi-lint reading as a clean check instead of an error.
        root = go_project(self.tmp / "missing")
        nowhere = self.tmp / "nowhere"
        nowhere.mkdir()
        # A nonexistent OMI_LINT_DIR is authoritative for locate(); with no script there
        # the wrapper reports the missing plugin instead of a clean result.
        for name, args in (("omi-check.py", ["--root", str(root)]),
                           ("omi_db_docs.py", ["--root", str(root)]),
                           ("omi_db_entry.py", ["--root", str(root)]),
                           ("omi_db_plan_check.py", ["plan.sql"])):
            with self.subTest(name=name):
                p = subprocess.run([sys.executable, str(SCRIPTS / name), *args], capture_output=True,
                                   text=True, encoding="utf-8", timeout=30,
                                   env=dict(os.environ, OMI_LINT_DIR=str(nowhere),
                                            HOME=str(self.tmp / "nohome"), USERPROFILE=str(self.tmp / "nohome"),
                                            CLAUDE_PROJECT_DIR=""), cwd=str(self.tmp))
                self.assertEqual(p.returncode, 2, (name, p.stdout, p.stderr))
                self.assertEqual(p.stderr.strip().splitlines(), [INSTALL], (name, p.stderr))
                self.assertNotIn("omi-check: OK", p.stdout)


if __name__ == "__main__":
    unittest.main()
