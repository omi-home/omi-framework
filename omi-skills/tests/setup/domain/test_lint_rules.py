"""lint_rules: the lint command, config names and install hint of each stack."""
import unittest

from helpers import SCRIPTS  # noqa: F401
from omi_skills.setup.domain.lint_rules import CONFIG_NAMES, INSTALL_HINTS, LINT_COMMANDS, go_rules_to_add


class LintRules(unittest.TestCase):
    def test_commands_are_the_spec_ones(self):
        # Catches: a lint command that skips a missing tool (npx without --no-install).
        self.assertEqual(LINT_COMMANDS, {"go": "golangci-lint run ./...", "react": "npx --no-install eslint .",
                                         "nextjs": "npx --no-install eslint .", "typescript": "npx --no-install eslint ."})

    def test_every_stack_has_names_and_one_hint(self):
        for stack in LINT_COMMANDS:
            with self.subTest(stack=stack):
                self.assertTrue(CONFIG_NAMES[stack])
                self.assertEqual(len(INSTALL_HINTS[stack].splitlines()), 1)

    def test_config_names_cover_every_accepted_file(self):
        # Catches: an app's own config not seen, then overwritten or doubled.
        self.assertLessEqual({".golangci.yml", ".golangci.yaml", ".golangci.toml", ".golangci.json"},
                             set(CONFIG_NAMES["go"]))
        want = {f"eslint.config.{e}" for e in ("js", "mjs", "cjs", "ts", "mts", "cts")}
        self.assertLessEqual(want, set(CONFIG_NAMES["react"]))
        self.assertEqual(CONFIG_NAMES["react"], CONFIG_NAMES["nextjs"])
        self.assertEqual(CONFIG_NAMES["typescript"], CONFIG_NAMES["react"])

    def test_typescript_install_hint_has_no_web_plugin(self):
        # Catches: a web plugin forced on a TypeScript API at install time.
        self.assertEqual(INSTALL_HINTS["typescript"], "npm install --save-dev eslint @eslint/js typescript-eslint")

    def test_go_rules_to_add_starts_at_linters_and_skips_a_complete_config(self):
        tpl = "version: \"2\"\n# c\nlinters:\n  a: 1\n"
        self.assertEqual(go_rules_to_add("x", tpl), ["linters:", "  a: 1"])
        self.assertEqual(go_rules_to_add("**/internal/*/domain/** **/internal/*/usecase/**", tpl), [])
        self.assertEqual(go_rules_to_add("**/internal/*/domain/**", tpl), ["linters:", "  a: 1"])


if __name__ == "__main__":
    unittest.main()
