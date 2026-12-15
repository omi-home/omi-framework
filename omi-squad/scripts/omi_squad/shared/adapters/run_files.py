"""A task's run folder (`.omi/squad/runs/<KEY>/`) and the workspace files a use case reads: text in, text out."""
from pathlib import Path

from ..domain.paths import runs_dir
from ..domain.squad import Squad


class RunFiles:
    """Files of a task's run folder by name (`report.md`, `run-3.json`, `context/plan/x.md`); UTF-8, LF line ends.
    A write creates the folder."""

    def __init__(self, sq: Squad):
        self.sq = sq

    def _file(self, key: str, name: str) -> Path:
        return Path(runs_dir(self.sq, key)) / name

    def read(self, key: str, name: str) -> str | None:
        """The file's text; None when it cannot be read (gone, a folder)."""
        try:
            return self._file(key, name).read_text(encoding="utf-8")
        except OSError:
            return None

    def write(self, key: str, name: str, text: str) -> None:
        path = self._file(key, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def append(self, key: str, name: str, text: str) -> None:
        path = self._file(key, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def remove(self, key: str, name: str) -> None:
        """A file already gone is no error."""
        self._file(key, name).unlink(missing_ok=True)

    def exists(self, key: str, name: str) -> bool:
        return self._file(key, name).exists()

    def names(self, key: str, pattern: str) -> list[str]:
        """Names in the run folder matching the glob `pattern`, sorted as text."""
        folder = Path(runs_dir(self.sq, key))
        return sorted(p.relative_to(folder).as_posix() for p in folder.glob(pattern))

    def move(self, key: str, src: str, dst: str) -> None:
        """Rename `src` to `dst`, replacing it."""
        self._file(key, src).replace(self._file(key, dst))

    def path(self, key: str, name: str) -> str:
        """The file's host path, for an argv or a message only."""
        return str(self._file(key, name))

    def read_workspace(self, rel: str) -> str | None:
        """A workspace file's text (`rel` from the workspace root); None when it is no file."""
        path = Path(self.sq.root) / rel
        return path.read_text(encoding="utf-8") if path.is_file() else None
