"""The layout trees and code samples of the Go and React guides pass omi-check."""
import re
import tempfile
import unittest

from helpers import PLUGIN, make_project, run_main

SKILLS = PLUGIN / "skills"
GO = SKILLS / "backend/references/go.md"
REACT = SKILLS / "ui-design/references/react-nextjs-layout.md"
MOD = "example.com/shop"


def section(text, heading):
    """The text of one `## heading` section."""
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert m, heading
    return m.group(1)


def tree_paths(block):
    """Paths of the files in an indented tree block (a name with a dot; `dir/` lines are folders)."""
    stack, out = [], []
    for line in block.splitlines():
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        name = re.split(r"\s{2,}", line.strip())[0]
        while stack and stack[-1][0] >= indent:
            stack.pop()
        base = "".join(p for _, p in stack)
        if name.endswith("/"):
            stack.append((indent, name))
        elif "." in name.split("/")[-1]:
            out.append(base + name)
    return out


def fenced(text, lang=None):
    return [(m.group(1), m.group(2)) for m in re.finditer(r"```(\w*)\n(.*?)```", text, re.S)
            if lang is None or m.group(1) in lang]


def sample_path(body):
    m = re.match(r"//\s*([\w./\[\]()@-]+)", body)
    return m.group(1) if m and "/" in m.group(1) else None


def content(path):
    name = path.rsplit("/", 1)[-1]
    if path.endswith(".go"):
        return "package main\n" if name == "main.go" else f"package {path.split('/')[-2].replace('-', '')}\n"
    if name.endswith((".ts", ".tsx")):
        return "export const x = 1;\n"
    return "\n"


class LayoutGuidesE2E(unittest.TestCase):
    def check(self, stack, files):
        root = make_project(tempfile.mkdtemp(), {"apps": [{"path": "app", "stack": stack}], "architecture": True},
                            {f"app/{p}": c for p, c in files.items()})
        return run_main(["--root", str(root)])

    def tree_files(self, guide, heading, prefix):
        block = fenced(section(guide.read_text(encoding="utf-8"), heading))[0][1]
        paths = [p for p in tree_paths(block)]
        self.assertTrue(paths, heading)
        return {p[len(prefix):]: content(p[len(prefix):]) for p in paths if p.startswith(prefix)}

    def samples(self, guide, langs):
        out = {}
        for _, body in fenced(guide.read_text(encoding="utf-8"), langs):
            path = sample_path(body)
            if path:
                out[path] = body
        return out

    def test_go_tree_is_ok(self):
        files = self.tree_files(GO, "Layout", "api/")
        files["go.mod"] = f"module {MOD}\n"
        files["cmd/api/main.go"] = "package main\n"
        code, out = self.check("go", files)
        self.assertEqual(code, 0, out)
        self.assertIn("omi-check: OK", out)

    def test_go_samples_pass_at_their_path(self):
        samples = self.samples(GO, ("go",))
        self.assertTrue(samples)
        for path, body in samples.items():
            with self.subTest(path=path):
                files = {"go.mod": f"module {MOD}\n", "cmd/api/main.go": "package main\n",
                         "internal/orders/domain/order.go": "package domain\n", path: body}
                code, out = self.check("go", files)
                self.assertEqual(code, 0, out)

    def test_react_tree_is_ok(self):
        files = self.tree_files(REACT, "React (Vite)", "web/")
        code, out = self.check("react", files)
        self.assertEqual(code, 0, out)

    def test_nextjs_tree_is_ok(self):
        files = self.tree_files(REACT, "Next.js (App Router)", "web/")
        code, out = self.check("nextjs", files)
        self.assertEqual(code, 0, out)

    def test_react_samples_pass_at_their_path(self):
        samples = self.samples(REACT, ("ts", "tsx"))
        self.assertTrue(samples)
        for path, body in samples.items():
            with self.subTest(path=path):
                stack = "nextjs" if path.startswith(("app/", "src/app/")) else "react"
                files = {path: body}
                if stack == "react":
                    files.update({"src/main.tsx": "", "src/App.tsx": ""})
                code, out = self.check(stack, files)
                self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
