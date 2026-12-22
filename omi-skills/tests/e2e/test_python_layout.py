"""A Python app laid out as python.md shows passes omi-check with architecture on."""
import tempfile
import unittest
from pathlib import Path

from helpers import PLUGIN, make_project, run_main

GUIDE = PLUGIN / "skills/backend/references/python.md"
CONFIG = {"apps": [{"path": "api", "stack": "python"}], "architecture": True}

# The imports the guide teaches, so the `layers` rule runs on its wiring.
IMPORTS = {
    "src/shop_api/features/orders/use_cases/place_order.py":
        "from ..domain.order import X\nfrom ..ports import X as Y\n",
    "src/shop_api/features/orders/adapters/repository.py": "from ..ports import X\n",
    "src/shop_api/entry/main.py":
        "from ..features.orders.adapters.router import X\nfrom ..shared.adapters.errors import Y\n",
}


def layout_files() -> list[str]:
    """Paths of the first code block under '## Layout' in python.md, app-relative."""
    block = GUIDE.read_text(encoding="utf-8").split("## Layout", 1)[1].split("```")[1]
    files, stack = [], []
    for line in block.splitlines()[1:]:
        if not line.strip():
            continue
        parts = line.split()
        token = parts[0]
        if token == "api/":
            continue
        indent = (len(line) - len(line.lstrip())) // 2
        del stack[indent - 1:]
        stack.append(token)
        if not token.endswith("/"):
            files.append("".join(stack))
            del stack[-1]
    return files


class PythonLayout(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_guide_layout_passes(self):
        # Catches: python.md teaching a layout that omi-check refuses.
        files = layout_files()
        self.assertIn("src/shop_api/entry/main.py", [f.replace("<pkg>", "shop_api") for f in files])
        bodies, placed = {}, set()
        for f in files:
            f = f.replace("<pkg>", "shop_api").replace("<feature>", "orders")
            placed.add(f)
            name = f.rsplit("/", 1)[-1]
            bodies[f"api/{f}"] = IMPORTS.get(f, "" if name == "__init__.py" or name.endswith(".toml") else "X = 1\n")
        self.assertLessEqual(set(IMPORTS), placed)  # a renamed guide file must not drop its import body
        root = make_project(self.tmp, CONFIG, bodies)
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 0, out)

    def test_scaffold_passes(self):
        # Catches: the python template drifting from the layout rule.
        from omi_skills.setup.adapters.templates import Templates
        from omi_skills.setup.use_cases.scaffold import scaffold
        root = make_project(self.tmp, CONFIG, {"api/.keep": ""})
        scaffold(root, "api", "python", Templates(), name="Shop Api")
        self.assertTrue((root / "api/src/shop_api/entry/main.py").exists())
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
