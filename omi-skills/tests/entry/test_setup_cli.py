"""setup_cli entry: detect, migrate, isolation and scaffold commands over a throwaway project."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from helpers import LINT_SCRIPTS, PLUGIN, SCRIPTS, make_project

sys.path.insert(0, str(SCRIPTS))
import omi_skills.entry.setup_cli as setup_cli  # noqa: E402
from omi_skills.setup.adapters.project_tree import ProjectTree  # noqa: E402
from omi_skills.setup.use_cases.detect import detect  # noqa: E402


def run(argv):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        code = setup_cli.main(argv)
    return code, out.getvalue()


class SetupCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_makefile_test_wins_and_write_never_overwrites(self):
        # Catches: invented per-app commands when the project has one; clobbering an existing config.
        root = make_project(self.tmp, None, {"go.mod": "", "Makefile": "test:\n\tgo test ./...\n"})
        self.assertEqual(detect(root, ProjectTree())["config"]["verify"], ["make test"])
        self.assertEqual(run(["detect", "--root", str(root), "--write"])[0], 0)
        written = json.loads((root / ".omi/omi-setting.json").read_text(encoding="utf-8"))["skills"]
        self.assertEqual(written["apps"], [{"path": ".", "stack": "go"}])
        self.assertEqual(run(["detect", "--root", str(root), "--write"])[0], 1)

    def test_write_opts_in_an_empty_project_and_fills_it_later(self):
        # Catches: an empty project refused; hand-set keys lost or a listed app overwritten afterwards.
        root = make_project(self.tmp, None, {"api/.git/HEAD": "ref: refs/heads/main\n"})
        argv = ["detect", "--root", str(root), "--write"]
        settings = root / ".omi/omi-setting.json"
        hint = "omi-setup: no app found yet; run detect --write again once one exists"
        code, out = run(argv)
        self.assertEqual(code, 0)
        self.assertIn(hint, out)
        first = settings.read_bytes()
        skills = json.loads(first)["skills"]
        self.assertEqual((skills["apps"], skills["architecture"]), ([], True))
        self.assertEqual(run(argv)[0], 0)
        self.assertEqual(settings.read_bytes(), first)
        check = subprocess.run([sys.executable, str(LINT_SCRIPTS / "omi-check.py"), "--root", str(root)],
                               capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

        data = json.loads(first)
        data["skills"]["mode"] = "warn"
        settings.write_text(json.dumps(data), encoding="utf-8")
        (root / "api/go.mod").write_text("module x\n", encoding="utf-8")
        (root / "api/main.go").write_text("package main\n", encoding="utf-8")
        code, out = run(argv)
        self.assertEqual(code, 0)
        self.assertNotIn(hint, out)
        skills = json.loads(settings.read_bytes())["skills"]
        self.assertEqual(skills["apps"], [{"path": "api", "stack": "go"}])
        self.assertEqual((skills["mode"], skills["architecture"]), ("warn", True))
        filled = settings.read_bytes()
        self.assertEqual(run(argv)[0], 1)
        self.assertEqual(settings.read_bytes(), filled)

    def test_write_prints_the_saved_section_after_filling_it(self):
        # Catches: the proposal printed for a filled section, so setup asks about rules that are already on.
        for flags in ([], ["--json"]):
            with self.subTest(flags=flags):
                root = make_project(self.tmp / f"p{len(flags)}", None, {})
                root.mkdir(exist_ok=True)
                argv = ["detect", "--root", str(root), "--write", *flags]
                self.assertEqual(run(argv)[0], 0)
                settings = root / ".omi/omi-setting.json"
                data = json.loads(settings.read_bytes())
                data["skills"].update(mode="warn", verify=["make lint"])
                settings.write_text(json.dumps(data), encoding="utf-8")
                (root / "api/internal/orders").mkdir(parents=True)
                (root / "api/internal/orders/service.go").write_text("package orders\n", encoding="utf-8")
                (root / "api/go.mod").write_text("module x\n", encoding="utf-8")
                (root / "Makefile").write_text("test:\n\tgo test ./...\n", encoding="utf-8")
                out = io.StringIO()
                with redirect_stdout(out), redirect_stderr(io.StringIO()):
                    self.assertEqual(setup_cli.main(argv), 0)
                text = out.getvalue()
                printed = json.loads(text)["config"] if flags else json.JSONDecoder().raw_decode(text)[0]
                self.assertEqual(printed, json.loads(settings.read_bytes())["skills"])
                self.assertEqual((printed["mode"], printed["architecture"], printed["verify"]),
                                 ("warn", True, ["make lint"]))
                self.assertNotIn("architecture rules are off", text)

    def test_write_with_json_keeps_the_no_app_hint_off_stdout(self):
        # Catches: the hint breaking the JSON a caller parses.
        root = make_project(self.tmp, None, {})
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = setup_cli.main(["detect", "--root", str(root), "--write", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["config"]["apps"], [])
        self.assertIn("no app found yet", err.getvalue())

    def test_write_merges_and_never_overwrites(self):
        # Catches: setup dropping another module's section, or replacing an existing skills section.
        root = make_project(self.tmp, '{"version": 1, "squad": {"maxParallel": 3}}', {"go.mod": ""})
        self.assertEqual(run(["detect", "--root", str(root), "--write"])[0], 0)
        data = json.loads((root / ".omi/omi-setting.json").read_text(encoding="utf-8"))
        self.assertEqual(data["squad"], {"maxParallel": 3})
        self.assertEqual(data["skills"]["apps"], [{"path": ".", "stack": "go"}])
        self.assertEqual(run(["detect", "--root", str(root), "--write"])[0], 1)

    def test_write_refuses_while_legacy_exists(self):
        # Catches: two configs side by side, the legacy one silently ignored.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}]}, {"go.mod": ""}, legacy=True)
        self.assertEqual(run(["detect", "--root", str(root), "--write"])[0], 1)
        self.assertFalse((root / ".omi").exists())

    def test_refuses_repo_root(self):
        # Catches: .omi/ and .claude/ written into a code repo instead of the workspace that holds it.
        root = make_project(self.tmp, None, {"go.mod": "", ".git/HEAD": "ref: refs/heads/main\n"})
        self.assertEqual(run(["detect", "--root", str(root), "--write"])[0], 2)
        self.assertEqual(run(["migrate", "--root", str(root)])[0], 2)
        self.assertFalse((root / ".omi").exists())

    def test_field_feedback_writes_the_section_once(self):
        # Catches: the flags not reaching the section, or a second run overwriting it.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}]}, {"go.mod": ""})
        fw = self.tmp / "fw"
        (fw / ".omi" / "board").mkdir(parents=True)
        (fw / ".omi" / "board" / "board.db").write_text("")
        argv = ["field-feedback", "--root", str(root), "--workspace", str(fw), "--no-project-label",
                "--redact", "acme", "shop"]
        self.assertEqual(run(argv)[0], 0)
        data = json.loads((root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        self.assertEqual(data["field_feedback"], {"workspace": fw.resolve().as_posix(), "project_label": False,
                                                  "redact": ["acme", "shop"]})
        self.assertIn("skills", data)
        self.assertEqual(run(argv)[0], 1)

    def test_migrate_moves_config_and_state(self):
        # Catches: a migration that loses the baseline or leaves the legacy files behind.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}], "mode": "warn"},
                            {"go.mod": "", ".omi-skills/baseline.json": '{"version": 1, "violations": []}',
                             ".omi-skills/.gitignore": "state.json\n"}, legacy=True)
        code, text = run(["migrate", "--root", str(root)])
        self.assertEqual(code, 0)
        self.assertIn("removed .omi-skills/", text)
        data = json.loads((root / ".omi/omi-setting.json").read_text(encoding="utf-8"))
        self.assertEqual(data, {"version": 1, "skills": {"apps": [{"path": ".", "stack": "go"}], "mode": "warn"}})
        self.assertTrue((root / ".omi/state/baseline.json").is_file())
        self.assertFalse((root / ".omi-skills.json").exists())
        self.assertFalse((root / ".omi-skills").exists())

    def test_migrate_keeps_unknown_files_and_other_sections(self):
        # Catches: migrate deleting a file it does not know, or dropping squad's section.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}]},
                            {"go.mod": "", ".omi-skills/notes.txt": "mine", ".omi/omi-setting.json": '{"squad": {"x": 1}}'},
                            legacy=True)
        self.assertEqual(run(["migrate", "--root", str(root)])[0], 0)
        data = json.loads((root / ".omi/omi-setting.json").read_text(encoding="utf-8"))
        self.assertEqual(data["squad"], {"x": 1})
        self.assertEqual((root / ".omi-skills/notes.txt").read_text(encoding="utf-8"), "mine")

    def test_migrate_prints_no_line_about_a_missing_legacy_folder(self):
        # Catches: "kept .omi-skills/" printed when the folder never existed.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}]}, {"go.mod": ""}, legacy=True)
        code, text = run(["migrate", "--root", str(root)])
        self.assertEqual(code, 0)
        self.assertNotIn(".omi-skills/", text)

    def test_migrate_twice_touches_nothing(self):
        # Catches: a second run failing half-way or rewriting the migrated file.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}]}, {"go.mod": ""}, legacy=True)
        self.assertEqual(run(["migrate", "--root", str(root)])[0], 0)
        before = (root / ".omi/omi-setting.json").read_bytes()
        self.assertEqual(run(["migrate", "--root", str(root)])[0], 1)
        self.assertEqual((root / ".omi/omi-setting.json").read_bytes(), before)

    def test_migrate_refuses_when_skills_already_there(self):
        # Catches: migrate overwriting a skills section someone already wrote; nothing may move then.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}]},
                            {"go.mod": "", ".omi-skills/state.json": "{}"})
        (root / ".omi-skills.json").write_text('{"apps": [{"path": ".", "stack": "go"}]}', encoding="utf-8")
        self.assertEqual(run(["migrate", "--root", str(root)])[0], 1)
        self.assertTrue((root / ".omi-skills.json").is_file())
        self.assertTrue((root / ".omi-skills/state.json").is_file())

    def test_scaffold_help_omits_plugin(self):
        # Catches: --stack help advertising `plugin`, which has no scaffold.
        buf = io.StringIO()
        with redirect_stdout(buf), self.assertRaises(SystemExit):
            setup_cli.main(["--help"])
        text = " ".join(buf.getvalue().split())
        stack_help = text.rsplit("--stack STACK", 1)[1].split("--name", 1)[0]
        self.assertIn("go", stack_help)
        self.assertIn("typescript", stack_help)
        self.assertNotIn("plugin", stack_help)

    def test_scaffold_cli(self):
        code, out = run(["scaffold", "--root", str(self.tmp), "--app", "api", "--stack", "go"])
        self.assertEqual(code, 0)
        self.assertIn("created api/cmd/api/main.go", out)
        self.assertIn("omi-setup: 2 created, 0 already there", out)

    def test_scaffold_refuses_plugin(self):
        code, err = run(["scaffold", "--root", str(self.tmp), "--app", "fw", "--stack", "plugin"])
        self.assertEqual(code, 1)
        self.assertIn("has no scaffold", err)

    def test_scaffold_typescript_cli(self):
        # Catches: the CLI not accepting the TypeScript API stack or copying its skeleton.
        code, out = run(["scaffold", "--root", str(self.tmp), "--app", "api", "--stack", "typescript"])
        self.assertEqual(code, 0, out)
        self.assertIn("created api/src/entry/index.ts", out)
        self.assertTrue((self.tmp / "api/src/features/.gitkeep").is_file())
        self.assertTrue((self.tmp / "api/src/shared/.gitkeep").is_file())

    def test_lint_prints_the_block_for_an_own_go_config(self):
        config = {"apps": [{"path": "api", "stack": "go"}], "architecture": True}
        root = make_project(self.tmp, config, {"api/.golangci.yml": "version: \"2\"\n"})
        code, out = run(["lint", "--root", str(root), "--app", "api"])
        self.assertEqual(code, 0)
        self.assertIn("kept api/.golangci.yml", out)
        self.assertIn("add to api/.golangci.yml (merge into its linters section, as YAML):", out)
        self.assertIn("depguard", out)
        self.assertEqual((root / "api/.golangci.yml").read_text(encoding="utf-8"), "version: \"2\"\n")

    def test_lint_refuses_an_app_with_layers_and_writes_nothing(self):
        # Catches: lint exiting 0 (or writing) for an app whose table the template would contradict.
        config = {"apps": [{"path": "api", "stack": "go", "layers": {"internal/domain": []}}],
                  "architecture": True}
        root = make_project(self.tmp, config, {"api/go.mod": "module x\n"})
        before = (root / ".omi/omi-setting.json").read_bytes()
        code, out = run(["lint", "--root", str(root), "--app", "api"])
        self.assertEqual(code, 1)
        self.assertIn("app 'api' declares its own layers; the template is for the feature layout", out)
        self.assertFalse((root / "api/.golangci.yml").exists())
        self.assertEqual((root / ".omi/omi-setting.json").read_bytes(), before)

    def test_scaffold_refuses_an_app_with_layers_and_writes_nothing(self):
        # Catches: scaffold exiting 0 (or copying the feature skeleton) into a by-layer app.
        config = {"apps": [{"path": "api", "stack": "go", "layers": {"internal/domain": []}}]}
        root = make_project(self.tmp, config, {"api/go.mod": "module x\n"})
        code, out = run(["scaffold", "--root", str(root), "--app", "api", "--stack", "go"])
        self.assertEqual(code, 2)
        self.assertIn("app 'api' declares its own layers; the template is for the feature layout", out)
        self.assertFalse((root / "api/cmd").exists())
        self.assertFalse((root / "api/internal").exists())

    def test_lint_writes_config_and_command_on_a_real_project(self):
        # Catches: lint not wired to the CLI; the command added twice; an unsupported stack accepted.
        config = {"apps": [{"path": "web", "stack": "react", "verify": ["npm test"]},
                           {"path": "api", "stack": "python"}], "architecture": True}
        root = make_project(self.tmp, config, {"web/package.json": "{}\n", "api/x.py": ""})
        self.assertEqual(run(["lint", "--root", str(root), "--app", "web"])[0], 0)
        self.assertTrue((root / "web/eslint.omi.mjs").exists() and (root / "web/eslint.config.mjs").exists())
        for _ in range(2):
            run(["lint", "--root", str(root), "--app", "web"])
        apps = json.loads((root / ".omi/omi-setting.json").read_text(encoding="utf-8"))["skills"]["apps"]
        self.assertEqual((apps[0]["verify"], apps[0]["lint"]), (["npm test"], ["npx --no-install eslint ."]))
        self.assertEqual(run(["lint", "--root", str(root), "--app", "api"])[0], 1)
        self.assertEqual(run(["lint", "--root", str(root), "--app", "nope"])[0], 1)
        off = make_project(self.tmp / "off", {"apps": [{"path": "web", "stack": "react"}]}, {"web/package.json": "{}\n"})
        self.assertEqual(run(["lint", "--root", str(off), "--app", "web"])[0], 1)
        self.assertFalse((off / "web/eslint.omi.mjs").exists())

    def test_lint_with_tokens_writes_only_the_style_check(self):
        # Catches: --tokens not wired; ESLint files written too; a missing `scripts/`; architecture needed.
        root = make_project(self.tmp, {"apps": [{"path": "web", "stack": "react"}]}, {"web/src/styles/tokens.css": ""})
        argv = ["lint", "--root", str(root), "--app", "web", "--tokens"]
        command = "node scripts/check-tokens.mjs src src/styles/tokens.css"
        hint = "install if missing: npm install --save-dev typescript@6\n"
        self.assertEqual(run([*argv, "src/styles/tokens.css"]),
                         (0, f"created web/scripts/check-tokens.mjs\nadded {command} to lint of web\n{hint}"))
        self.assertEqual((root / "web/scripts/check-tokens.mjs").read_bytes(),
                         (PLUGIN / "templates/style/check-tokens.mjs").read_bytes())
        self.assertEqual(run([*argv, "src/styles/tokens.css"]), (0, hint))
        self.assertEqual(json.loads((root / ".omi/omi-setting.json").read_text(encoding="utf-8"))["skills"]["apps"],
                         [{"path": "web", "stack": "react", "lint": [command]}])
        self.assertEqual({p.name for p in (root / "web").iterdir()}, {"src", "scripts"})
        for tokens, message in (("src/no.css", "no such tokens file: web/src/no.css"),
                                ("src", "no such tokens file: web/src"),
                                ("", "no such tokens file: web"),
                                ("../x.css", "--tokens must be a file inside the app")):
            with self.subTest(tokens=tokens):
                self.assertEqual(run([*argv, tokens]), (1, f"omi-setup: {message}\n"))


if __name__ == "__main__":
    unittest.main()
