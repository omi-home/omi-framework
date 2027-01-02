"""write_style_check use case over fakes: the script, its one command, other tokens files, refused paths and stacks."""
import copy
import unittest
from pathlib import PurePosixPath

from helpers import SCRIPTS  # noqa: F401
from omi_skills.setup.use_cases.write_style_check import write_style_check

ROOT = PurePosixPath("/p")
SCRIPT = "/p/web/scripts/check-tokens.mjs"
TOKENS = "src/styles/tokens.css"
COMMAND = f"node scripts/check-tokens.mjs src {TOKENS}"
HINT = "install if missing: npm install --save-dev typescript@6"


class FakeDisk:
    """The ports Templates, AppFiles and SettingsFile over one dict of files."""

    def __init__(self, app, *names, architecture=True):
        self.files = {f"/p/web/{name}": "" for name in names}
        self.data = {"version": 1, "skills": {"apps": [{"path": "web", **app}], "architecture": architecture}}
        self.saves = 0

    def style(self):
        return "// the script\n"

    def is_dir(self, path):
        return any(name.startswith(f"{path}/") for name in self.files)

    def present(self, path):
        return str(path) in self.files

    is_file = present

    def read(self, path):
        return copy.deepcopy(self.data) if path == ROOT else self.files[str(path)]

    def write(self, path, text):
        self.files[str(path)] = text

    def save(self, root, data):
        self.data = copy.deepcopy(data)
        self.saves += 1

    def app(self):
        return self.data["skills"]["apps"][0]


def run(disk, tokens=TOKENS, app="web"):
    return write_style_check(ROOT, app, tokens, disk, disk, disk)


class WriteStyleCheck(unittest.TestCase):
    def test_react_app_gets_the_script_and_one_command(self):
        disk = FakeDisk({"stack": "react", "verify": ["npm test"]}, TOKENS)
        self.assertEqual(run(disk), ["created web/scripts/check-tokens.mjs", f"added {COMMAND} to lint of web", HINT])
        self.assertEqual(disk.files[SCRIPT], "// the script\n")
        self.assertEqual(disk.app(), {"path": "web", "stack": "react", "verify": ["npm test"], "lint": [COMMAND]})

    def test_second_run_prints_only_the_hint(self):
        # Catches: a second command, or settings saved without a change.
        disk = FakeDisk({"stack": "react"}, TOKENS)
        run(disk)
        self.assertEqual(run(disk), [HINT])
        self.assertEqual((disk.app()["lint"], disk.saves), ([COMMAND], 1))

    def test_edited_script_is_replaced(self):
        disk = FakeDisk({"stack": "react", "lint": [COMMAND]}, TOKENS)
        disk.files[SCRIPT] = "// mine\n"
        self.assertEqual(run(disk), ["updated web/scripts/check-tokens.mjs", HINT])
        self.assertEqual(disk.files[SCRIPT], "// the script\n")

    def test_source_folder_comes_from_the_app(self):
        # Catches: the source folder guessed from the tokens path; a file named `src` taken for the folder.
        for stack, names, want in (
                ("nextjs", ["shared/styles/tokens.css"], ". shared/styles/tokens.css"),
                ("nextjs", ["styles/tokens.css", "src"], ". styles/tokens.css"),
                ("react", ["styles/tokens.css", "src/main.tsx"], "src styles/tokens.css")):
            with self.subTest(names=names):
                disk = FakeDisk({"stack": stack}, *names)
                run(disk, names[0])
                self.assertEqual(disk.app()["lint"], [f"node scripts/check-tokens.mjs {want}"])

    def test_command_with_other_arguments_is_replaced(self):
        # Catches: two checks with different tokens files; an entry's `paths` or the user's own command lost.
        old = "node scripts/check-tokens.mjs src old.css"
        own = f"{old} && npm run x"
        for lint, want in (
                (["a", old, "b"], ["a", COMMAND, "b"]),
                ([{"run": old, "paths": ["src/"]}], [{"run": COMMAND, "paths": ["src/"]}]),
                ([old, COMMAND], [COMMAND]),
                (["node scripts/check-tokens.mjs"], [COMMAND]),
                ([own], [own, COMMAND])):
            with self.subTest(lint=lint):
                disk = FakeDisk({"stack": "react", "lint": lint}, TOKENS)
                self.assertIn(f"added {COMMAND} to lint of web", run(disk))
                self.assertEqual((disk.app()["lint"], disk.saves), (want, 1))

    def test_older_command_in_verify_moves_to_lint(self):
        disk = FakeDisk({"stack": "react", "verify": ["npm test", "node scripts/check-tokens.mjs src old.css"]}, TOKENS)
        self.assertIn(f"moved {COMMAND} from verify to lint of web", run(disk))
        self.assertEqual((disk.app()["verify"], disk.app()["lint"]), (["npm test"], [COMMAND]))

    def test_path_is_stored_with_slashes(self):
        for tokens in (r"src\styles\tokens.css", "./src/styles/tokens.css", "src/x/../styles/tokens.css"):
            with self.subTest(tokens=tokens):
                disk = FakeDisk({"stack": "react"}, TOKENS)
                run(disk, tokens)
                self.assertEqual(disk.app()["lint"], [COMMAND])

    def test_path_a_shell_would_split_is_quoted(self):
        # Catches: a route group of Next.js breaking the command in the shell, or a second run adding it again.
        disk = FakeDisk({"stack": "nextjs"}, "app/(shop)/tokens.css")
        for _ in range(2):
            run(disk, "app/(shop)/tokens.css")
        self.assertEqual(disk.app()["lint"], ["node scripts/check-tokens.mjs . 'app/(shop)/tokens.css'"])

    def assert_refused(self, disk, message, *args, **kwargs):
        before = dict(disk.files)
        with self.assertRaises(ValueError) as caught:
            run(disk, *args, **kwargs)
        self.assertEqual(str(caught.exception), message)
        self.assertEqual((disk.files, disk.saves), (before, 0))

    def test_missing_file_is_refused(self):
        self.assert_refused(FakeDisk({"stack": "react"}), "no such tokens file: web/src/styles/tokens.css")

    def test_path_outside_the_app_is_refused(self):
        for tokens in ("../x.css", r"..\x.css", "src/../../x.css", "..", "/x.css", "C:/x.css", r"C:\x.css"):
            with self.subTest(tokens=tokens):
                self.assert_refused(FakeDisk({"stack": "react"}, TOKENS), "--tokens must be a file inside the app", tokens)

    def test_other_stacks_are_refused(self):
        for stack in ("go", "typescript", "python"):
            with self.subTest(stack=stack):
                self.assert_refused(FakeDisk({"stack": stack}, TOKENS), "--tokens is for react and nextjs apps")

    def test_unknown_app_is_refused(self):
        self.assert_refused(FakeDisk({"stack": "react"}, TOKENS), "no app 'nope' in the skills config", app="nope")

    def test_architecture_off_works(self):
        disk = FakeDisk({"stack": "react"}, TOKENS, architecture=False)
        run(disk)
        self.assertEqual(disk.app()["lint"], [COMMAND])


if __name__ == "__main__":
    unittest.main()
