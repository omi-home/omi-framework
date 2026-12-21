"""Database CLI: flag risky statements in a generated deploy (diff) script."""
import sys
from pathlib import Path

from omi_skills.database.domain.risky import risky


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: omi_db_plan_check.py <script.sql>", file=sys.stderr)
        return 2
    path = Path(argv[0])
    found = risky(path.read_text(encoding="utf-8-sig", errors="replace"))
    for line, kind in found:
        print(f"{path.as_posix()}:{line}: {kind}")
    print(f"omi_db_plan_check: {len(found)} risky statement(s)")
    return 1 if found else 0
