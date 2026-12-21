"""Marker lines and blame from git."""
import re
import subprocess
from pathlib import Path

from omi_skills.debt.domain.markers import COMMENT


class GitHits:
    def hits(self, root: Path, folder: str, marker: str) -> list[tuple[str, int, str]] | None:
        """None when git is missing or fails."""
        regex = "(^|[[:space:]])" + COMMENT + " ?" + re.escape(marker) + ":"
        try:
            # -z and quotePath=false: paths come back raw (non-ASCII, colons) instead of C-quoted.
            run = subprocess.run(
                ["git", "-c", "core.quotePath=false", "grep", "--no-index", "--exclude-standard",
                 "-z", "-n", "-I", "-i", "-E", regex, "--", folder or "."],
                cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
        except OSError:
            return None
        if run.returncode not in (0, 1):  # 1 = no match
            return None
        hits = []
        for line in run.stdout.splitlines():
            parts = line.split("\0", 2)
            if len(parts) == 3 and parts[1].isdigit():
                hits.append((parts[0].replace("\\", "/"), int(parts[1]), parts[2]))
        return hits


class GitBlame:
    def blame(self, root: Path, path: str, line: int) -> str:
        try:
            run = subprocess.run(["git", "blame", "--porcelain", f"-L{line},{line}", "--", path],
                                 cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
        except OSError:
            return ""
        m = re.search(r"(?m)^author (.*)$", run.stdout)
        return m.group(1) if m else ""
