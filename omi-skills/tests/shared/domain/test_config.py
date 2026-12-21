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


if __name__ == "__main__":
    unittest.main()
