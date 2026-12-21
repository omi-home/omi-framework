"""Filesystem adapter for migration and database documentation files."""
import hashlib
import os
from fnmatch import fnmatchcase
from pathlib import Path

from omi_skills.shared.adapters import state_store

from ..domain.table_rules import PARSERS, SKIP_SUFFIXES


class MigrationFiles:
    def migration_files(self, root, app) -> list[str]:
        root = Path(root)
        base = root / app.path
        glob = app.migrations.rstrip("/")
        if app.stack == "database":
            found = (Path(directory) / filename for directory, _, filenames in os.walk(base) for filename in filenames)
            candidates = [path for path in found if fnmatchcase(path.relative_to(base).as_posix(), glob + "/*")]
        else:
            candidates = base.glob(glob + "/**/*")
        return sorted(
            path.relative_to(root).as_posix()
            for path in candidates
            if path.is_file() and path.suffix in PARSERS
            and not path.name.endswith(SKIP_SUFFIXES) and path.name != "__init__.py"
        )

    def read(self, root, rel: str) -> str:
        return (Path(root) / rel).read_text(encoding="utf-8", errors="replace")

    def hashes(self, root, rels: list[str]) -> dict[str, str]:
        return {rel: hashlib.sha1((Path(root) / rel).read_bytes()).hexdigest() for rel in rels}

    def doc_files(self, root, app) -> list[str]:
        directory = Path(root) / app.path / app.docs_dir()
        return sorted(path.relative_to(root).as_posix() for path in directory.glob("*.md"))


class StateFiles:
    def load_state(self, root) -> dict:
        return state_store.load_state(Path(root))

    def save_state(self, root, state: dict) -> None:
        state_store.save_state(Path(root), state)
