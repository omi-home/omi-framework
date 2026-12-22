"""The shipped linter configs hold exactly the library lists of library_rules (no drift)."""
import re
import unittest

from helpers import PLUGIN, SCRIPTS  # noqa: F401
from omi_skills.architecture.domain.library_rules import (
    GO_IO_PACKAGES, GO_PURE_PACKAGES, NODE_IO_MODULES, WEB_HTTP_CLIENTS, WEB_UI_LIBRARIES,
)

LINT = PLUGIN / "templates/lint"
KNOWN_WEB = set(WEB_HTTP_CLIENTS) | set(WEB_UI_LIBRARIES) | set(NODE_IO_MODULES)


def _quoted(text: str) -> set[str]:
    return set(re.findall(r'"([^"\n]+)"', text))


def _list(text: str, name: str) -> list[str]:
    body = re.search(rf"const {name} = \[(.*?)\];", text, re.S).group(1)
    return re.findall(r'"([^"]+)"', body)


class LintTemplates(unittest.TestCase):
    def test_go_depguard_denies_io_packages_and_allows_pure_ones(self):
        # Catches: GO_IO_PACKAGES growing without .golangci.yml following.
        text = (LINT / "go/.golangci.yml").read_text(encoding="utf-8")
        self.assertIn('version: "2"', text)
        self.assertIn("- depguard", text)
        for glob, name in (("**/internal/*/domain/**", "domain"), ("**/internal/*/usecase/**", "usecase")):
            block = re.split(r"^        (?=\w+:$)", text, flags=re.M)
            block = next(b for b in block if b.startswith(f"{name}:"))
            self.assertIn(f'"{glob}"', block)
            self.assertIn('"!$test"', block)
            allow, deny = block.split("deny:")
            allowed = re.findall(r'- "([^"]+)"', allow.split("allow:")[1])
            denied = re.findall(r'pkg: "([^"]+)"', deny)
            # depguard matches by string prefix: only "x$" (exact) and "x/" (path) forms, never a bare "x".
            for entry in (*allowed, *denied):
                self.assertRegex(entry, r"(\$|/)$", f"{name}: {entry} is a bare prefix")
            for names, entries in ((set(GO_PURE_PACKAGES), allowed), (set(GO_IO_PACKAGES), denied)):
                self.assertEqual(set(entries), {f"{n}$" for n in names} | {f"{n}/" for n in names}, name)

    def test_web_configs_deny_exactly_the_lists(self):
        # Catches: a library missing from the layer that must refuse it; a denied library outside the lists.
        for stack in ("react", "nextjs"):
            text = (LINT / stack / "eslint.omi.mjs").read_text(encoding="utf-8")
            with self.subTest(stack=stack):
                self.assertEqual(_list(text, "NODE_IO"), list(NODE_IO_MODULES))
                self.assertEqual(_list(text, "HTTP_CLIENTS"), list(WEB_HTTP_CLIENTS))
                self.assertEqual(_list(text, "UI_LIBRARIES"), list(WEB_UI_LIBRARIES))
                self.assertIn('name: "fetch"', text)
                self.assertIn("no-restricted-imports", text)

    def test_each_list_is_used_by_the_layers_that_must_deny_it(self):
        # Catches: UI libraries refused outside model, or Node I/O and HTTP clients missing from a layer.
        for stack in ("react", "nextjs"):
            text = (LINT / stack / "eslint.omi.mjs").read_text(encoding="utf-8")
            parts = text.split("    // ")[1:]
            layers = {p.split("\n", 1)[0]: p for p in parts}
            self.assertEqual(list(layers), ["model", "use-cases", "api", "components", "entry"])
            for name in ("model", "use-cases", "components"):
                self.assertIn("noIo", layers[name])
                self.assertIn("noHttp", layers[name])
            for name in ("api", "entry"):
                self.assertNotIn("noIo", layers[name])
            for name, body in layers.items():
                self.assertEqual("UI_LIBRARIES" in body, name == "model", name)

    def test_library_patterns_are_anchored_regexes(self):
        # Catches: an unanchored gitignore pattern refusing our own ./net or ../model/next module.
        for stack in ("react", "nextjs"):
            text = (LINT / stack / "eslint.omi.mjs").read_text(encoding="utf-8")
            self.assertIn('const lib = (names, node = false) => `^${node ? "(node:)?" : ""}(${names.join("|")})(/.*)?$`;', text)
            self.assertNotIn("flatMap", text)

    def test_config_imports_omi_last(self):
        for stack, last in (("react", "eslint-plugin-react-hooks"), ("nextjs", "eslint-config-next")):
            text = (LINT / stack / "eslint.config.mjs").read_text(encoding="utf-8")
            for name in ("@eslint/js", "typescript-eslint", last, "./eslint.omi.mjs"):
                self.assertIn(name, text)
            self.assertGreater(text.rindex("...omi"), text.rindex("recommended"))


if __name__ == "__main__":
    unittest.main()
