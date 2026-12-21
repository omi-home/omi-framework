"""FileSource: an app's files via `file_walk.iter_files`, their texts via the filesystem."""
from pathlib import Path

from .file_walk import iter_files


class FileSource:
    def files(self, cfg, app, exts) -> list[str]:
        """Project-relative paths of the app's files ending in one of `exts`."""
        return [app.project_path(rel) for rel in sorted(iter_files(cfg, app, tuple(exts)))]

    def read(self, path: Path) -> str:
        return Path(path).read_text(encoding="utf-8", errors="replace")

    def exists(self, path: Path) -> bool:
        return Path(path).is_file()
