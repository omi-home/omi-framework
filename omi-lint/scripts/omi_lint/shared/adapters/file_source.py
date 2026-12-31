"""FileSource: an app's files via `file_walk.iter_files`, their texts via the filesystem."""
from pathlib import Path

from .file_walk import IGNORED_DIRS, is_ignored, iter_files


class FileSource:
    def files(self, cfg, app, exts) -> list[str]:
        """App-relative paths of the app's files ending in one of `exts`."""
        return sorted(iter_files(cfg, app, tuple(exts)))

    def read(self, path: Path) -> str:
        return Path(path).read_text(encoding="utf-8", errors="replace")

    def exists(self, path: Path) -> bool:
        return Path(path).is_file()

    def ignored(self, cfg, project_path: str) -> bool:
        parts = project_path.split("/")
        for i, part in enumerate(parts):
            if i < len(parts) - 1 and part in IGNORED_DIRS:
                return True
            if is_ignored("/".join(parts[: i + 1]), cfg.ignore):
                return True
        return False
