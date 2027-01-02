"""The shipped linter configs hold exactly the library lists of library_rules (no drift)."""
import re
import unittest

from helpers import PLUGIN, SCRIPTS  # noqa: F401
from omi_lint.architecture.domain.web_layout import WebPlace, web_place
from omi_lint.architecture.domain.library_rules import (
    GO_IO_PACKAGES, GO_PURE_PACKAGES, NODE_IO_MODULES, TS_DATABASE_DRIVERS, TS_FRAMEWORKS,
    WEB_HTTP_CLIENTS, WEB_UI_LIBRARIES,
)

LINT = PLUGIN / "templates/lint"
KNOWN_WEB = set(WEB_HTTP_CLIENTS) | set(WEB_UI_LIBRARIES) | set(NODE_IO_MODULES)


def _quoted(text: str) -> set[str]:
    return set(re.findall(r'"([^"\n]+)"', text))


def _list(text: str, name: str) -> list[str]:
    body = re.search(rf"const {name} = \[(.*?)\];", text, re.S).group(1)
    return re.findall(r'"([^"]+)"', body)


def _block_list(block: str, key: str) -> list[str]:
    body = re.search(rf"\b{key}: \[(.*?)\]", block, re.S).group(1)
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

    def test_typescript_config_denies_exactly_the_lists(self):
        # Catches: a TypeScript library list drifting from library_rules, or a missing rule.
        text = (LINT / "typescript/eslint.omi.mjs").read_text(encoding="utf-8")
        self.assertEqual(_list(text, "NODE_IO"), list(NODE_IO_MODULES))
        self.assertEqual(_list(text, "HTTP_CLIENTS"), list(WEB_HTTP_CLIENTS))
        self.assertEqual(_list(text, "FRAMEWORKS"), list(TS_FRAMEWORKS))
        self.assertEqual(_list(text, "DATABASE_DRIVERS"), list(TS_DATABASE_DRIVERS))
        self.assertIn('name: "fetch"', text)
        self.assertIn("no-restricted-imports", text)

    def test_typescript_lists_are_used_by_the_three_layers_only(self):
        # Catches: a library refused outside domain, ports and use-cases, or missing from one of them.
        text = (LINT / "typescript/eslint.omi.mjs").read_text(encoding="utf-8")
        parts = text.split("    // ")[1:]
        layers = {p.split("\n", 1)[0]: p for p in parts}
        self.assertEqual(list(layers), ["domain", "ports", "use-cases", "adapters"])
        for name, constant in (("noIo", "NODE_IO"), ("noHttp", "HTTP_CLIENTS"),
                               ("noFramework", "FRAMEWORKS"), ("noDb", "DATABASE_DRIVERS")):
            line = next(l for l in text.splitlines() if l.startswith(f"const {name}"))
            self.assertIn(f"lib({constant}", line)
        for name in ("domain", "ports", "use-cases"):
            for rule in ("noIo", "noHttp", "noFramework", "noDb", "noFetch"):
                self.assertIn(rule, layers[name])
        for rule in ("noIo", "noHttp", "noFramework", "noDb", "noFetch"):
            self.assertNotIn(rule, layers["adapters"])

    def test_typescript_layers_refuse_folders_and_entry(self):
        # Catches: a layer missing its folder refusal, the ports files, or the entry boundary.
        text = (LINT / "typescript/eslint.omi.mjs").read_text(encoding="utf-8")
        parts = text.split("    // ")[1:]
        layers = {p.split("\n", 1)[0]: p for p in parts}
        refused = {"domain": ("use-cases", "adapters"), "ports": ("use-cases", "adapters"),
                   "use-cases": ("adapters",), "adapters": ()}
        self.assertIn('const ENTRY = ["**/entry/**"];', text)
        for name, folders in refused.items():
            for folder in folders:
                self.assertIn(f'layer("{folder}")', layers[name], name)
            self.assertIn("[ENTRY,", layers[name], name)
        ports_imports = _list(text, "PORTS_IMPORTS")
        self.assertEqual(ports_imports, ["**/ports", "**/ports.ts", "**/ports.js"])
        for specifier in ("../ports", "../ports.ts", "../ports.js", "@/features/orders/ports"):
            self.assertTrue(any(_glob_re(g).match(specifier) for g in ports_imports), specifier)
        self.assertIn("[PORTS_IMPORTS,", layers["domain"])
        self.assertIn('"**/features/*/ports.ts"', text)
        self.assertIn('"**/shared/ports.ts"', text)

    def test_typescript_test_files_are_free(self):
        # Catches: omi-lint leaving tests free while the TypeScript ESLint blocks refuse them.
        text = (LINT / "typescript/eslint.omi.mjs").read_text(encoding="utf-8")
        layers = {p.split("\n", 1)[0]: p for p in text.split("    // ")[1:]}
        for name in ("domain", "use-cases", "adapters"):
            self.assertIn('ignores: ["**/*.{test,spec}.*"]', layers[name], name)
        self.assertNotIn("ignores:", layers["ports"])
        for stack in ("react", "nextjs"):
            web = (LINT / stack / "eslint.omi.mjs").read_text(encoding="utf-8")
            self.assertNotIn("**/*.{test,spec}.*", web)
        ignores = _glob_re(_block_list(layers["domain"], "ignores")[0])
        for rel in ("src/features/orders/domain/order.test.ts",
                    "src/features/orders/use-cases/order.spec.ts"):
            self.assertIsNotNone(ignores.match(rel), rel)
        self.assertIsNone(ignores.match("src/features/orders/domain/order.ts"))

    def test_typescript_domain_source_still_refuses_node_io(self):
        # Catches: the test ignores swallowing real domain files that import node:fs.
        text = (LINT / "typescript/eslint.omi.mjs").read_text(encoding="utf-8")
        domain = text.split("    // domain\n", 1)[1].split("  {\n    // ports", 1)[0]
        self.assertIn("noIo", domain)
        self.assertIn('lib(NODE_IO, true)', text)
        self.assertIn("fs", NODE_IO_MODULES)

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

    def test_typescript_config_imports_omi_last_and_ignores_wrangler(self):
        # Catches: a web plugin in the API config, omi spread too early, or .wrangler left linted.
        text = (LINT / "typescript/eslint.config.mjs").read_text(encoding="utf-8")
        for name in ("@eslint/js", "typescript-eslint", "./eslint.omi.mjs", '".wrangler/**"'):
            self.assertIn(name, text)
        self.assertNotIn("react-hooks", text)
        self.assertGreater(text.rindex("...omi"), text.rindex("recommended"))


if __name__ == "__main__":
    unittest.main()
