"""The same layer table drives omi-skills' checks and the squad's task packet: one text, or both refuse."""
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3]
SKILLS_SCRIPTS = PLUGIN.parent / "omi-skills" / "scripts"
if str(SKILLS_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILLS_SCRIPTS))

GOOD_APPS = [
    {
        "path": "minibox/src/backend/services/identity",
        "stack": "go",
        "layers": {
            "internal/domain": [],
            "internal/app": ["internal/domain"],
            "internal/store": ["internal/app", "internal/domain"],
            "internal/api": ["internal/app", "internal/domain"],
        },
        "pure_layers": ["internal/domain", "internal/app"],
    },
    {
        "path": "api",
        "stack": "go",
        "layers": {"./internal/domain/": ["internal/domain"], "internal/store": []},
    },
    {
        "path": "minibox/a",
        "stack": "go",
        "layers": {"internal/domain": [], "internal/app": ["internal/domain"]},
        "normalize_path": "./minibox/a",
    },
    {
        "path": ".",
        "stack": "go",
        "layers": {"internal/domain": [], "internal/app": ["internal/domain"]},
    },
]

BROKEN_APPS = [
    {"stack": "react", "layers": {"internal/domain": []}},
    {"stack": "go", "layers": None},
    {"stack": "go", "layers": {}},
    {"stack": "go", "layers": []},
    {"stack": "go", "layers": "internal/domain"},
    {"stack": "go", "layers": {"cmd/api": []}},
    {"stack": "go", "layers": {"domain": []}},
    {"stack": "go", "layers": {"internal/../domain": []}},
    {"stack": "go", "layers": {"internal/a/../b": []}},
    {"stack": "go", "layers": {"/internal/domain": []}},
    {"stack": "go", "layers": {"internal/domain": [], "./internal/domain/": []}},
    {"stack": "go", "layers": {"internal/domain": "internal/app"}},
    {"stack": "go", "layers": {"internal/domain": [1]}},
    {"stack": "go", "layers": {"internal/domain": [], "internal/app": ["internal/store"]}},
    {"stack": "go", "layers": {"internal/domain": []}, "pure_layers": "internal/domain"},
    {"stack": "go", "layers": {"internal/domain": []}, "pure_layers": [1]},
    {"stack": "go", "layers": {"internal/domain": []}, "pure_layers": ["internal/store"]},
    {"stack": "go", "layers": {"internal/domain": []}, "pure_layers": None},
    {"stack": "go", "pure_layers": ["internal/domain"]},
]


class LayoutTables(unittest.TestCase):
    def test_good_apps_describe_identically(self):
        # Catches: the packet's Layout drifting from the session start text for a good table.
        from omi_skills.shared.domain.layer_table import describe, parse

        from omi_squad.agents.domain.packet_text import layout

        for good in GOOD_APPS:
            app = {k: v for k, v in good.items() if k != "normalize_path"}
            path_arg = good.get("normalize_path", good["path"])
            app = {**app, "path": path_arg}
            with self.subTest(path=good["path"]):
                shown = path_arg.replace("\\", "/").removeprefix("./")
                shown = "/".join(p for p in shown.split("/") if p and p != ".") or "."
                expected = "\n".join(describe(shown, parse(app, "apps[0]")))
                self.assertEqual(layout([app], None), expected)

    def test_broken_apps_are_refused_by_both(self):
        # Catches: a broken table printed in the packet, or refused by one side only.
        from omi_skills.shared.domain.layer_table import ConfigError, parse

        from omi_squad.agents.domain.packet_text import layout
        from omi_squad.shared.domain.errors import SquadError

        for i, broken in enumerate(BROKEN_APPS):
            app = {"path": f"minibox/app{i}", **broken}
            with self.subTest(app=app):
                with self.assertRaises(ConfigError):
                    parse(app, "apps[0]")
                with self.assertRaises(SquadError) as ctx:
                    layout([app], "minibox")
                self.assertIn(f"minibox/app{i}", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
