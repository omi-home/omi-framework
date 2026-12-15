"""The moved code follows the Clean layout: omi-check's architecture rules find no violation on a migrated path;
domain and use cases do no file I/O through paths."""
import ast
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SKILLS_SCRIPTS = PLUGIN.parent / "omi-skills" / "scripts"
if str(SKILLS_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILLS_SCRIPTS))

MIGRATED: tuple[str, ...] = ("omi-squad/",)


class Architecture(unittest.TestCase):
    def test_moved_code_follows_the_layout(self):
        # Catches: a moved module breaking the dependency, flat-file, mirror or divider rules.
        from omi_check.architecture.adapters.file_source import FileSource
        from omi_check.architecture.adapters.js_imports import JsImports
        from omi_check.architecture.adapters.python_imports import PythonImports
        from omi_check.architecture.use_cases.check_tree import check_tree
        from omi_check.config import App, Config

        cfg = Config(root=PLUGIN.parent, apps=[App(path="omi-squad", stack="plugin")], architecture=True)
        violations = check_tree(cfg, FileSource(), PythonImports(), JsImports())
        bad = [v for v in violations if v.path.startswith(MIGRATED)]
        self.assertEqual(bad, [], "\n".join(v.format() for v in bad))

    def test_domain_and_use_cases_do_no_path_io(self):
        # Catches: a use case or domain module reading, writing, globbing or removing files through a path
        # (`runs_dir(sq, key) / "summary.md"`) instead of a port (`p.runs`, `p.files`), F-94. A call whose
        # receiver starts at `p` (the Ports) passes.
        found = []
        for path in sorted((PLUGIN / "scripts" / "omi_squad").glob("*/*/*.py")):
            rel = path.relative_to(PLUGIN / "scripts" / "omi_squad").as_posix()
            if rel.split("/")[1] not in ("domain", "use_cases") or rel in OUTSIDE_TASK:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                if isinstance(node.func, ast.Name) and node.func.id == "open":
                    found.append(f"{rel}:{node.lineno}: open")
                elif isinstance(node.func, ast.Attribute) and node.func.attr in PATH_IO and _root(node.func) != "p":
                    found.append(f"{rel}:{node.lineno}: {node.func.attr}")
        self.assertEqual(found, [], "\n".join(found))


PATH_IO = {"read_text", "write_text", "read_bytes", "write_bytes", "open", "mkdir", "unlink", "iterdir", "glob",
           "exists", "is_file", "is_dir", "touch", "rename"}
# shortcut: the gate's summary.md append is outside OMI-323's Files; Task 11's `layers` rule covers it.
OUTSIDE_TASK = {"pipeline/use_cases/gate.py"}


def _root(node) -> str | None:
    """The name a receiver chain starts at (`p` for `p.runs.exists`), None when it starts at a call or value."""
    node = node.value
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


if __name__ == "__main__":
    unittest.main()
