"""`.omi/omi-setting.json`: read it for an import, rewrite it without the squad section."""
import json
from pathlib import Path

from ...shared.domain.errors import BoardError


class SettingFile:
    def __init__(self, root: Path):
        self.path = Path(root) / ".omi" / "omi-setting.json"

    def read(self):
        """(raw bytes, parsed dict) of the setting file, or (None, None) when there is none."""
        if not self.path.is_file():
            return None, None
        raw = self.path.read_bytes()
        try:
            setting = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise BoardError(f".omi/omi-setting.json: {exc}") from None
        return raw, setting

    def rewrite(self, raw: bytes, setting: dict) -> None:
        """Back the file up to `.bak`, then write it without the squad section."""
        rest = {k: v for k, v in setting.items() if k != "squad"}
        try:
            self.path.with_name(self.path.name + ".bak").write_bytes(raw)
            self.path.write_bytes((json.dumps(rest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        except OSError as exc:
            raise BoardError(f"cannot write {self.path}: {exc.strerror}") from None
