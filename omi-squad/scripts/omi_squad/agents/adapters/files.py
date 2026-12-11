"""Real filesystem primitives for packet building (behind the agents Files port)."""
import shutil
from pathlib import Path


class RealFiles:
    def is_file(self, path) -> bool:
        return Path(path).is_file()

    def exists(self, path) -> bool:
        return Path(path).exists()

    def remove_tree(self, path) -> None:
        shutil.rmtree(path)

    def copy_file(self, src, dst) -> None:
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    def copy_tree(self, src, dst) -> list:
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("approved"))
        return sorted(p for p in Path(dst).rglob("*") if p.is_file())
