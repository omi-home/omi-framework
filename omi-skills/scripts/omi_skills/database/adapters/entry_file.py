from pathlib import Path


class EntryFile:
    def read(self, path: Path) -> str | None:
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def write(self, path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8", newline="\n")
