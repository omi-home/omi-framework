"""Flag risky statements in a generated deploy (diff) script before a person approves it.

python omi_db_plan_check.py <script.sql>

Prints `<file>:<line>: <kind>` per finding; exit 1 when there are any, 0 otherwise.
PostgreSQL (pgschema) has no data-loss guard; for SQL Server it double-checks what
sqlpackage's BlockOnPossibleDataLoss lets through (rebuilds, type changes).
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from omi_check.sqlparse import IDENT, _line, _strip_sql_comments  # noqa: E402

SAFE_ALTER = r"(?:SET|DROP|ADD|RESET|TYPE)\b"
RISKY = [
    ("DROP TABLE", re.compile(r"\bDROP\s+TABLE\b", re.I)),
    ("DROP COLUMN", re.compile(r"\bDROP\s+COLUMN\b", re.I)),
    # PostgreSQL `ALTER COLUMN c TYPE t` / `SET DATA TYPE t`; SQL Server `ALTER COLUMN [c] NVARCHAR(100)`.
    ("ALTER COLUMN type", re.compile(
        rf"\bALTER\s+COLUMN\s+{IDENT}\s+(?:TYPE\b|SET\s+DATA\s+TYPE\b|(?!{SAFE_ALTER})[\w\[]+)", re.I)),
    ("DROP PRIMARY KEY", re.compile(rf"\bDROP\s+CONSTRAINT\s+(?:IF\s+EXISTS\s+)?(?=\S*(?:pkey|\bPK_|\bpk_|\[PK_))({IDENT})", re.I)),
    ("table rebuild", re.compile(r"\btmp_ms_xx_", re.I)),
]


def risky(sql: str) -> list[tuple[int, str]]:
    text = _strip_sql_comments(sql)
    found = {(_line(text, m.start()), kind) for kind, rx in RISKY for m in rx.finditer(text)}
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
