"""ui-design scripts: generated design-system files and stack search, against the real data."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

UI_SCRIPTS = Path(__file__).resolve().parent.parent.parent / "skills" / "ui-design" / "scripts"
if str(UI_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(UI_SCRIPTS))

from core import STACK_CURRENT_VERSIONS, search_stack  # noqa: E402
from design_system import _detect_page_type, generate_design_system  # noqa: E402
from detect_stack import detect  # noqa: E402


class DesignSystemFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        result = generate_design_system("crypto trading dark mode dashboard", "Dark Test", persist=True,
                                        page="login", output_dir=cls._tmp.name)
        cls.colors = result["design_system"]["colors"]
        folder = Path(result["persistence"]["design_system_dir"])
        cls.master = (folder / "MASTER.md").read_text(encoding="utf-8")
        cls.login = (folder / "pages" / "login.md").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_component_css_uses_palette(self):
        # Catches: white button text, white modals and light borders inside a dark palette.
        self.assertIn(f"color: {self.colors['on_accent']};", self.master)
        self.assertIn(f"background: {self.colors['card']};", self.master)
        self.assertIn(f"border: 1px solid {self.colors['border']};", self.master)
        self.assertNotIn("background: white", self.master)
        self.assertNotIn("color: white", self.master)

    def test_page_type_comes_from_page_name(self):
        # Catches: a login page labelled "Dashboard" because the project query says dashboard.
        self.assertIn("**Page Type:** Authentication", self.login)

    def test_file_references_are_relative(self):
        # Catches: links to design-system/MASTER.md, which skip the <project-slug>/ folder.
        self.assertIn("`pages/[page-name].md`", self.master)
        self.assertIn("`../MASTER.md`", self.login)
        self.assertNotIn("design-system/", self.master + self.login)


class PageTypeWords(unittest.TestCase):
    def test_whole_words_and_plurals(self):
        # Catches: "order" matching inside "border", or plurals no longer matching.
        self.assertEqual(_detect_page_type("border radius tokens", []), "General")
        self.assertEqual(_detect_page_type("orders", []), "Checkout / Payment")
        self.assertEqual(_detect_page_type("user-settings", []), "Settings / Profile")


class StackVersions(unittest.TestCase):
    def test_older_version_falls_back_with_note(self):
        # Catches: 0 results and "retry with other keywords" when only the version is older.
        older = STACK_CURRENT_VERSIONS["angular"][0] - 1
        result = search_stack(f"angular {older} signals forms", "angular")
        self.assertGreater(result["count"], 0)
        self.assertIn("older version", result.get("note", ""))
        self.assertNotIn("note", search_stack("signals forms", "angular"))


def run_script(name, *args):
    return subprocess.run([sys.executable, "-I", str(UI_SCRIPTS / name), *args], stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", timeout=60)


class DetectStack(unittest.TestCase):
    def test_stacks_from_project_files(self):
        # Catches: the model guessing a stack (a wrong default misroutes every stack search).
        import json
        cases = {
            "next+shadcn": ({"package.json": json.dumps({"dependencies": {"next": "15", "react": "19"}}),
                             "components.json": "{}"}, ["nextjs", "shadcn"]),
            "react-native": ({"package.json": json.dumps({"dependencies": {"react-native": "0.76", "react": "19"}})},
                             ["react-native"]),
            "flutter": ({"pubspec.yaml": "name: app"}, ["flutter"]),
            "wpf": ({"App/App.csproj": "<UseWPF>true</UseWPF>"}, ["wpf"]),
            "nothing": ({"README.md": "x"}, ["unknown"]),
            "rn, csproj in node_modules": ({"package.json": json.dumps({"dependencies": {"react-native": "1"}}),
                                            "node_modules/rnw/X.csproj": "UAP"}, ["react-native"]),
            "null deps": ({"package.json": json.dumps({"dependencies": None, "devDependencies": {"vue": "3"}})},
                          ["vue"]),
        }
        for name, (files, expected) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                for rel, text in files.items():
                    (Path(tmp) / rel).parent.mkdir(parents=True, exist_ok=True)
                    (Path(tmp) / rel).write_text(text, encoding="utf-8")
                self.assertEqual(detect(Path(tmp)), expected)


class CommandLine(unittest.TestCase):
    def test_scripts_run_isolated(self):
        # Catches: "No module named 'core'" when Python runs with -I (no script folder on sys.path).
        for name, args in (("search.py", ("modal focus", "--domain", "ux")), ("validate_data.py", ()),
                           ("detect_stack.py", (".",))):
            with self.subTest(name=name):
                p = run_script(name, *args)
                self.assertEqual(p.returncode, 0, p.stderr)

    def test_flags_without_their_mode_fail(self):
        # Catches: --page/--variance silently ignored, so nothing is written and nobody is told.
        cases = {("--design-system", "--page", "login"): "--page only work(s) with --persist",
                 ("--domain", "ux", "--variance", "3"): "--variance only work(s) with --design-system"}
        for args, message in cases.items():
            with self.subTest(args=args):
                p = run_script("search.py", "login", *args)
                self.assertEqual(p.returncode, 2)
                self.assertIn(message, p.stderr)


if __name__ == "__main__":
    unittest.main()
