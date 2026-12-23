"""migrate use case: legacy config and state moved into .omi through a settings port."""
import json
import sys
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.use_cases.migrate import migrate  # noqa: E402
from omi_skills.shared.domain.config import LEGACY_CONFIG, SETTINGS_PATH, STATE_DIR  # noqa: E402


class FakeFiles:
    def __init__(self, root, files, setting):
        self.root = root
        self.texts = {str(root / name): text for name, text in files.items()}
        self.setting = setting
        self.saved, self.moves, self.unlinked, self.made = [], [], [], []
        self.folder_exists = True

    def read(self, root):
        return self.setting

    def save(self, root, data):
        self.saved.append(data)
        return root / SETTINGS_PATH

    def read_text(self, path):
        return self.texts[str(path)]

    def is_file(self, path):
        return str(path) in self.texts

    def exists(self, path):
        return str(path) in self.texts

    def mkdir(self, path):
        self.made.append(path)

    def replace(self, src, dst):
        self.moves.append((src.name, dst.name))
        self.texts[str(dst)] = self.texts.pop(str(src))

    def unlink(self, path, missing_ok=False):
        self.unlinked.append((path.name, missing_ok))
        if str(path) in self.texts:
            del self.texts[str(path)]

    def rmdir(self, path):
        held = any(name.startswith(str(path)) for name in self.texts)
        return "kept" if held else ("removed" if self.folder_exists else "absent")


class Migrate(unittest.TestCase):
    def setUp(self):
        self.root = Path("/workspace")

    def test_migrate_moves_known_state_files(self):
        # Catches: a baseline left behind in the legacy folder, or a state file not moved under .omi.
        files = FakeFiles(self.root, {LEGACY_CONFIG: '{"apps": [{"path": ".", "stack": "go"}]}',
                                      ".omi-skills/baseline.json": '{"violations": []}',
                                      ".omi-skills/.gitignore": "state.json\n"}, {})
        lines = migrate(self.root, files)
        self.assertEqual(lines, [f"moved {LEGACY_CONFIG} -> {SETTINGS_PATH} (skills)",
                                 f"moved .omi-skills/baseline.json -> {STATE_DIR}/baseline.json",
                                 "removed .omi-skills/"])
        self.assertEqual(files.saved[0], {"version": 1,
                                          "skills": {"apps": [{"path": ".", "stack": "go"}]}})
        self.assertEqual(files.moves, [("baseline.json", "baseline.json")])
        self.assertIn((LEGACY_CONFIG, False), files.unlinked)

    def test_migrate_keeps_files_it_does_not_know(self):
        # Catches: migrate deleting a user's file, or refusing because the legacy folder is not empty.
        files = FakeFiles(self.root, {LEGACY_CONFIG: '{"apps": [{"path": ".", "stack": "go"}]}',
                                      ".omi-skills/notes.txt": "mine"}, {})
        lines = migrate(self.root, files)
        self.assertEqual(lines, [f"moved {LEGACY_CONFIG} -> {SETTINGS_PATH} (skills)",
                                 f"kept .omi-skills/ (holds files omi-skills does not know)"])
        self.assertEqual(files.moves, [])
        self.assertIn(str(self.root / ".omi-skills/notes.txt"), files.texts)

    def test_migrate_refuses_invalid_json(self):
        # Catches: a broken legacy config being silently replaced by an empty skills section.
        files = FakeFiles(self.root, {LEGACY_CONFIG: "{oops"}, {})
        with self.assertRaisesRegex(ValueError, "invalid JSON"):
            migrate(self.root, files)
        self.assertEqual(files.saved, [])

    def test_migrate_refuses_a_section_without_apps_before_touching_anything(self):
        # Catches: the legacy mode and ignore lost when its apps are merged into an empty section.
        legacy = '{"apps": [{"path": ".", "stack": "go"}], "mode": "warn", "ignore": ["x"]}'
        files = FakeFiles(self.root, {LEGACY_CONFIG: legacy, ".omi-skills/baseline.json": "{}"},
                          {"version": 1, "skills": {"apps": []}})
        with self.assertRaisesRegex(ValueError, "already has a skills section, not overwritten"):
            migrate(self.root, files)
        self.assertEqual((files.saved, files.moves, files.unlinked, files.made), ([], [], [], []))
        self.assertEqual(files.texts[str(self.root / LEGACY_CONFIG)], legacy)

    def test_migrate_prints_nothing_about_a_legacy_folder_that_is_absent(self):
        # Catches: "kept .omi-skills/" printed for a folder that never existed.
        files = FakeFiles(self.root, {LEGACY_CONFIG: '{"apps": [{"path": ".", "stack": "go"}]}'}, {})
        files.folder_exists = False
        self.assertEqual(migrate(self.root, files), [f"moved {LEGACY_CONFIG} -> {SETTINGS_PATH} (skills)"])


if __name__ == "__main__":
    unittest.main()
