"""Flag risky statements in a generated deploy (diff) script before a person approves it.

python omi_db_plan_check.py <script.sql>

Prints `<file>:<line>: <kind>` per finding; exit 1 when there are any, 0 otherwise.
PostgreSQL (pgschema) plans drops and type changes without a data-loss guard.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from omi_skills.database.domain.sqlparse import IDENT, line_of, strip_sql_comments  # noqa: E402

RISKY = [
    ("DROP TABLE", re.compile(r"\bDROP\s+TABLE\b", re.I)),
    ("DROP COLUMN", re.compile(r"\bDROP\s+COLUMN\b", re.I)),
    ("ALTER COLUMN type", re.compile(rf"\bALTER\s+COLUMN\s+{IDENT}\s+(?:SET\s+DATA\s+)?TYPE\b", re.I)),
    ("DROP PRIMARY KEY", re.compile(rf"\bDROP\s+CONSTRAINT\s+(?:IF\s+EXISTS\s+)?(?=\S*(?:pkey|\bpk_))({IDENT})", re.I)),
]


def risky(sql: str) -> list[tuple[int, str]]:
    text = strip_sql_comments(sql)
    found = {(line_of(text, m.start()), kind) for kind, rx in RISKY for m in rx.finditer(text)}
    return sorted(found)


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


if __name__ == "__main__":
    sys.exit(main())
