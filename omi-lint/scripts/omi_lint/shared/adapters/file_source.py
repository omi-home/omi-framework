"""FileSource: an app's files via `file_walk.iter_files`, their texts via the filesystem."""
from pathlib import Path

from .file_walk import is_ignored, iter_files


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
        return any(is_ignored("/".join(parts[:i]), cfg.ignore)
                   for i in range(1, len(parts) + 1))
