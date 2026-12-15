"""The moved code follows the Clean layout: omi-check's architecture rules find no violation on a migrated path;
domain and use cases do no file I/O through paths."""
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
        # receiver starts at a parameter typed with a ports class passes (F-107).
        from omi_check.architecture.adapters.python_imports import PythonImports
        from omi_check.architecture.domain.dependency import io_call_problem
        from omi_check.architecture.domain.place import Place

        found = []
        for path in sorted((PLUGIN / "scripts" / "omi_squad").glob("*/*/*.py")):
            rel = path.relative_to(PLUGIN / "scripts" / "omi_squad").as_posix()
            layer = rel.split("/")[1]
            if layer not in ("domain", "use_cases"):
                continue
            for call in PythonImports().io_calls(path.read_text(encoding="utf-8")):
                if io_call_problem(Place("omi_squad", None, layer), call):
                    found.append(f"{rel}:{call.line}: {call.name}")
        self.assertEqual(found, [], "\n".join(found))


if __name__ == "__main__":
    unittest.main()
