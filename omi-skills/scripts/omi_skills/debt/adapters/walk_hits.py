"""Marker lines from a plain directory walk (no git)."""
import os
from pathlib import Path

from omi_skills.debt.domain.markers import pattern
from omi_skills.shared.adapters.file_walk import IGNORED_DIRS

MAX_BYTES = 2_000_000  # fallback walk: skip files this big (bundles, data)


class WalkHits:
    def hits(self, root: Path, folder: str, marker: str) -> list[tuple[str, int, str]]:
        pat = pattern(marker)
        hits = []
        for dirpath, dirs, files in os.walk(root / folder if folder else root):
            # Without git there is no .gitignore: skip build output and hidden folders too.
            dirs[:] = [d for d in dirs if d not in IGNORED_DIRS and not d.startswith(".")]
            for f in files:
                path = Path(dirpath) / f
                try:
                    if path.stat().st_size > MAX_BYTES:
                        continue
                    text = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                rel = path.relative_to(root).as_posix()
                for n, line in enumerate(text.splitlines(), 1):
                    if pat.search(line):
                        hits.append((rel, n, line))
        return hits
