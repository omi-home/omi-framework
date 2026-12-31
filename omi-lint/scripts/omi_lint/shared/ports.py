"""Outside capabilities used by shared use cases."""
from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class FileSource(Protocol):
    """Files of an app, their texts and existence (the walk and the filesystem)."""

    def files(self, cfg, app, exts) -> list[str]:
        """App-relative paths of an app's files ending in one of `exts`."""
        ...

    def read(self, path: Path) -> str:
        """Text of one file; raises OSError when it cannot be read."""
        ...

    def exists(self, path: Path) -> bool:
        """Whether a file is there (the plan check's on-disk probe)."""
        ...

    def ignored(self, cfg, project_path: str) -> bool:
        """Whether the walk prunes at `project_path` or one of its parent folders."""
        ...
