"""The shipped linter configs hold exactly the library lists of library_rules (no drift)."""
import re
import unittest

from helpers import PLUGIN, SCRIPTS  # noqa: F401
from omi_skills.architecture.domain.web_layout import WebPlace, web_place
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


def _glob_re(glob: str) -> re.Pattern:
    """Minimal glob: `**`, `*`, `{a,b}` (empty alternative allowed)."""
    out, i = "", 0
    while i < len(glob):
        c = glob[i]
        if glob[i:i + 2] == "**":
            out, i = out + ".*", i + 2
            continue
        if c == "{":
            j = glob.index("}", i)
            out += "(?:" + "|".join(re.escape(a) for a in glob[i + 1:j].split(",")) + ")"
            i = j + 1
            continue
        out += "[^/]*" if c == "*" else re.escape(c)
        i += 1
    return re.compile(out + "$")


class LintTemplates(unittest.TestCase):
    def test_go_depguard_denies_io_packages_and_allows_pure_ones(self):
        # Catches: GO_IO_PACKAGES or GO_PURE_PACKAGES growing without .golangci.yml following.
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
            for pure in (*GO_PURE_PACKAGES, "net/mail"):
                for form in (f"{pure}$", f"{pure}/"):
                    self.assertIn(f'- "{form}"', allow, f"{name}: {form} must be allowed")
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

    def test_entry_globs_cover_every_web_place_entry(self):
        # Catches: an entry file web_place accepts that the eslint entry rule does not cover.
        names = {
            "react": [f"src/{n}.{e}" for n in ("main", "App", "index") for e in ("ts", "tsx", "js", "jsx")],
            "nextjs": [f"{d}{n}.{e}" for d in ("", "src/") for n in ("middleware", "proxy", "instrumentation")
                       for e in ("ts", "js")],
        }
        for stack, files in names.items():
            text = (LINT / stack / "eslint.omi.mjs").read_text(encoding="utf-8")
            globs = _list(text, "ENTRY_FILES")
            for rel in files:
                with self.subTest(stack=stack, rel=rel):
                    self.assertEqual(web_place(rel, stack), WebPlace("entry", None, None))
                    self.assertTrue(any(_glob_re(g).match(rel) for g in globs), (rel, globs))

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
