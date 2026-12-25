import unittest
from pathlib import PurePath

import helpers  # noqa: F401
from omi_skills.shared.domain.config import ConfigError, SETTINGS_PATH, parse_skills


class Config(unittest.TestCase):
    def test_parse_skills_rejects_app_path_that_is_not_a_folder(self):
        with self.assertRaisesRegex(ConfigError, "path 'api' is not a folder"):
            parse_skills(PurePath("/w"), SETTINGS_PATH,
                         {"apps": [{"path": "api", "stack": "go"}]},
                         is_dir=lambda p: False)

    def test_parse_skills_reads_architecture_flag(self):
        cfg = parse_skills(PurePath("/w"), SETTINGS_PATH,
                           {"apps": [{"path": "api", "stack": "go"}], "architecture": True},
                           is_dir=lambda p: True)
        self.assertTrue(cfg.architecture)

    def test_parse_skills_reads_layers(self):
        # Catches: a declared layers table dropped when the app is parsed.
        cfg = parse_skills(PurePath("/w"), SETTINGS_PATH,
                           {"apps": [{"path": "api", "stack": "go",
                                      "layers": {"internal/domain": [], "internal/app": ["internal/domain"]},
                                      "pure_layers": ["internal/domain"]}]},
                           is_dir=lambda p: True)
        self.assertIsNotNone(cfg.apps[0].layers)
        self.assertEqual(cfg.apps[0].layers.imports,
                         {"internal/domain": (), "internal/app": ("internal/domain",)})
        self.assertEqual(cfg.apps[0].layers.pure, ("internal/domain",))

    def test_parse_skills_without_layers_gives_none(self):
        cfg = parse_skills(PurePath("/w"), SETTINGS_PATH,
                           {"apps": [{"path": "api", "stack": "go"}]}, is_dir=lambda p: True)
        self.assertIsNone(cfg.apps[0].layers)

    def test_parse_skills_rejects_layers_on_a_non_go_stack(self):
        # Catches: a layers table on a web app silently doing nothing.
        with self.assertRaisesRegex(ConfigError, "apps\\[0\\].*layers.*go|'stack'"):
            parse_skills(PurePath("/w"), SETTINGS_PATH,
                         {"apps": [{"path": "web", "stack": "react",
                                    "layers": {"internal/domain": []}}]},
                         is_dir=lambda p: True)

    def test_parse_skills_accepts_an_empty_app_list(self):
        # Catches: a project without an app yet rejected as a config error.
        cfg = parse_skills(PurePath("/w"), SETTINGS_PATH, {"apps": []}, is_dir=lambda p: True)
        self.assertEqual(cfg.apps, [])

    def test_parse_skills_rejects_apps_missing_or_not_a_list(self):
        # Catches: a typo in the apps key read as "no app", so nothing is checked.
        for data in ({}, {"apps": {}}, {"apps": None}):
            with self.subTest(data=data), self.assertRaisesRegex(ConfigError, "'apps' must be a list"):
                parse_skills(PurePath("/w"), SETTINGS_PATH, data, is_dir=lambda p: True)


if __name__ == "__main__":
    unittest.main()
