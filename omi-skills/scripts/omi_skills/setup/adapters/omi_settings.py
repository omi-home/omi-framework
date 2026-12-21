"""SettingsFile: the .omi/omi-setting.json file and the legacy files setup migrates."""
import json
import os
from pathlib import Path
from typing import Literal

from omi_skills.shared.adapters.settings_file import read_settings
from omi_skills.shared.domain.config import SETTINGS_PATH, ConfigError


def _save_settings(root: Path, data: dict) -> Path:
    target = root / SETTINGS_PATH
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="")
    return target


class SettingsFile:
    def read(self, root):
        try:
            return read_settings(root)
        except ConfigError as e:
            raise ValueError(str(e)) from None

    def save(self, root, data: dict):
        return _save_settings(root, data)

    def read_text(self, path) -> str:
        return path.read_text(encoding="utf-8-sig")

    def is_file(self, path) -> bool:
        return path.is_file()

    def exists(self, path) -> bool:
        return path.exists()

    def mkdir(self, path) -> None:
        Path(path).mkdir(parents=True, exist_ok=True)

    def replace(self, src, dst) -> None:
        os.replace(src, dst)

    def unlink(self, path, missing_ok: bool = False) -> None:
        Path(path).unlink(missing_ok=missing_ok)

    def rmdir(self, path) -> Literal["removed", "kept", "absent"]:
        try:
            Path(path).rmdir()
            return "removed"
        except OSError:
            return "kept" if Path(path).is_dir() else "absent"
