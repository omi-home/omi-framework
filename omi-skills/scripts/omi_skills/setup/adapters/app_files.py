"""AppFiles adapter: read, test for and write the files of an app."""
from pathlib import Path


class AppFiles:
    def present(self, path) -> bool:
        return Path(path).exists()

    def read(self, path) -> str:
        return Path(path).read_text(encoding="utf-8-sig")

    def write(self, path, text: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8", newline="\n")
