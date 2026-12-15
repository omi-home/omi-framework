from pathlib import Path

from ..domain.doc_paths import LEGACY_MARKER, MAX_FILE_BYTES, TEXT_SUFFIXES, FOLDERS, kind_of, lf, norm, title_of


class DocFiles:
    def __init__(self, root):
        self.root = Path(root) if root is not None else None

    def _design_content(self, folder: Path) -> str:
        parts = []
        for path in sorted((p for p in folder.rglob("*") if p.is_file()), key=lambda p: p.relative_to(folder).as_posix()):
            name = path.relative_to(folder).as_posix()
            if name == LEGACY_MARKER:
                continue
            text = None
            if path.suffix.lower() in TEXT_SUFFIXES and path.stat().st_size <= MAX_FILE_BYTES:
                try:
                    text = lf(path.read_bytes().decode("utf-8"))
                except UnicodeDecodeError:
                    pass
            parts.append(f"--- {name} (not stored)" if text is None else f"--- {name}\n{text}")
        return "\n".join(parts)

    def snapshot(self, rel: str) -> tuple[str, str, str] | None:
        """(kind, title, content) of a workspace-relative spec/plan file or design folder; None when it is gone."""
        rel = norm(rel)
        kind = kind_of(rel)
        path = self.root / rel
        if kind == "design":
            return (kind, path.name, self._design_content(path)) if path.is_dir() else None
        if not path.is_file():
            return None
        text = lf(path.read_bytes().decode("utf-8", errors="replace"))
        return kind, title_of(text, path.stem), text

    def scan(self) -> list[str]:
        found = []
        for folder, kind in FOLDERS.items():
            base = self.root / folder
            if not base.is_dir():
                continue
            if kind == "design":
                found += [f"{folder}/{p.name}" for p in base.iterdir() if p.is_dir()]
            else:
                found += [f"{folder}/{p.name}" for p in base.glob("*.md") if p.is_file()]
        return sorted(found)

    def exists(self, rel: str, kind: str) -> bool:
        if self.root is None:   # no workspace: nothing is reported missing
            return True
        path = self.root / rel
        return path.is_dir() if kind == "design" else path.is_file()

    def has_legacy_marker(self, rel: str) -> bool:
        return (self.root / rel / LEGACY_MARKER).is_file()
