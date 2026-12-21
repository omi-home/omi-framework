import re

from omi_skills.database.domain.sqlparse import IDENT, line_of, strip_sql_comments

RISKY = [
    ("DROP TABLE", re.compile(r"\bDROP\s+TABLE\b", re.I)),
    ("DROP COLUMN", re.compile(r"\bDROP\s+COLUMN\b", re.I)),
    ("ALTER COLUMN type", re.compile(rf"\bALTER\s+COLUMN\s+{IDENT}\s+(?:SET\s+DATA\s+)?TYPE\b", re.I)),
    ("DROP PRIMARY KEY", re.compile(rf"\bDROP\s+CONSTRAINT\s+(?:IF\s+EXISTS\s+)?(?=\S*(?:pkey|\bpk_))({IDENT})", re.I)),
]


def risky(sql: str) -> list[tuple[int, str]]:
    text = strip_sql_comments(sql)
    found = {(line_of(text, match.start()), kind) for kind, rx in RISKY for match in rx.finditer(text)}
    return sorted(found)
