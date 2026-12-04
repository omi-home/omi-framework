"""Regex-level extraction of tables and columns from migrations (SQL, Alembic, EF Core).

Not a SQL parser: enough to read names, primary keys and foreign keys (spec 6.7 rule 3).
Each parser returns (tables, (table, column) pairs given a foreign key by a later ALTER),
so the caller can match those across every migration file.
"""
import re
from dataclasses import dataclass, field


@dataclass
class Column:
    name: str
    line: int
    has_fk: bool


@dataclass
class Table:
    name: str
    line: int
    columns: list[Column] = field(default_factory=list)
    created: bool = True
    has_pk: bool = False


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _close(text: str, open_idx: int) -> int:
    """Index of the parenthesis closing the one at open_idx (skips quoted strings)."""
    depth, quote = 0, None
    for i in range(open_idx, len(text)):
        c = text[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def _blank(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))  # keep line numbers


def _strip_sql_comments(text: str) -> str:
    return re.sub(r"--[^\n]*|/\*.*?\*/", _blank, text, flags=re.S)


def _unquote(ident: str) -> str:
    return re.sub(r'["`\[\]]', "", ident).split(".")[-1]


IDENT = r'(?:[\w"`\[\]]+\.)?[\w"`\[\]]+'
CONSTRAINT_WORDS = {"CONSTRAINT", "PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "INDEX", "KEY", "EXCLUDE"}
CREATE_SQL = re.compile(rf"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?({IDENT})\s*\(", re.I)
ADD_SQL = re.compile(
    rf"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?({IDENT})\s+ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?({IDENT})([^;]*)",
    re.I,
)
ALTER_FK_SQL = re.compile(
    rf"ALTER\s+TABLE\s+(?:ONLY\s+)?({IDENT})\s+ADD\s+(?:CONSTRAINT\s+{IDENT}\s+)?FOREIGN\s+KEY\s*\(([^)]*)\)", re.I
)
FK_COLS = re.compile(r"FOREIGN\s+KEY\s*\(([^)]*)\)", re.I)


def _split_top(body: str, offset: int) -> list[tuple[str, int]]:
    parts, depth, quote, start = [], 0, None, 0
    for i, c in enumerate(body):
        if quote:
            if c == quote:
                quote = None
        elif c == "'":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append((body[start:i], offset + start))
            start = i + 1
    parts.append((body[start:], offset + start))
    return parts


def _cols(raw: str) -> list[str]:
    return [_unquote(c.strip()) for c in raw.split(",") if c.strip()]


def parse_sql(text: str) -> tuple[list[Table], set[tuple[str, str]]]:
    text = _strip_sql_comments(text)
    tables: list[Table] = []
    for m in CREATE_SQL.finditer(text):
        open_idx = m.end() - 1
        close = _close(text, open_idx)
        t = Table(_unquote(m.group(1)), _line(text, m.start()))
        fk: set[str] = set()
        for part, pos in _split_top(text[open_idx + 1:close], open_idx + 1):
            stripped = part.strip()
            if not stripped:
                continue
            upper = stripped.upper()
            if "PRIMARY KEY" in upper:
                t.has_pk = True
            if stripped.split()[0].upper() in CONSTRAINT_WORDS:
                for cols in FK_COLS.findall(stripped):
                    fk.update(_cols(cols))
                continue
            lead = len(part) - len(part.lstrip())
            t.columns.append(Column(_unquote(stripped.split()[0]), _line(text, pos + lead), "REFERENCES" in upper))
        for c in t.columns:
            c.has_fk = c.has_fk or c.name in fk
        tables.append(t)
    later_fk = {(_unquote(m.group(1)), c) for m in ALTER_FK_SQL.finditer(text) for c in _cols(m.group(2))}
    for m in ADD_SQL.finditer(text):
        col = _unquote(m.group(2))
        if col.upper() in CONSTRAINT_WORDS:
            continue
        table = _unquote(m.group(1))
        # shortcut: only the first column of a multi-column ADD is read; parse the list if MSSQL users hit it.
        has_fk = "REFERENCES" in m.group(3).upper()
        tables.append(Table(table, _line(text, m.start()), [Column(col, _line(text, m.start(2)), has_fk)], created=False))
    return tables, later_fk


ALEMBIC_CREATE = re.compile(r"op\.create_table\(\s*[\"'](\w+)[\"']")
ALEMBIC_COLUMN = re.compile(r"(?:sa\.)?Column\(\s*[\"'](\w+)[\"']")
ALEMBIC_ADD = re.compile(r"op\.add_column\(\s*[\"'](\w+)[\"']\s*,\s*(?:sa\.)?Column\(\s*[\"'](\w+)[\"']")
ALEMBIC_FK_CONSTRAINT = re.compile(r"ForeignKeyConstraint\(\s*\[([^\]]*)\]")
ALEMBIC_CREATE_FK = re.compile(
    r"op\.create_foreign_key\([^,]*,\s*[\"'](\w+)[\"']\s*,\s*[\"']\w+[\"']\s*,\s*\[([^\]]*)\]"
)


def _quoted(raw: str) -> list[str]:
    return re.findall(r"[\"'](\w+)[\"']", raw)


def parse_alembic(text: str) -> tuple[list[Table], set[tuple[str, str]]]:
    tables: list[Table] = []
    for m in ALEMBIC_CREATE.finditer(text):
        open_idx = text.index("(", m.start())
        body = text[open_idx:_close(text, open_idx) + 1]
        t = Table(m.group(1), _line(text, m.start()))
        t.has_pk = "PrimaryKeyConstraint" in body
        fk = {c for raw in ALEMBIC_FK_CONSTRAINT.findall(body) for c in _quoted(raw)}
        for cm in ALEMBIC_COLUMN.finditer(body):
            col_open = body.index("(", cm.start())
            span = body[col_open:_close(body, col_open)]
            t.has_pk = t.has_pk or "primary_key=True" in span
            t.columns.append(Column(cm.group(1), _line(text, open_idx + cm.start()),
                                    "ForeignKey(" in span or cm.group(1) in fk))
        tables.append(t)
    later_fk = {(m.group(1), c) for m in ALEMBIC_CREATE_FK.finditer(text) for c in _quoted(m.group(2))}
    for m in ALEMBIC_ADD.finditer(text):
        col_open = text.rindex("Column(", m.start(), m.start(2)) + len("Column")
        span = text[col_open:_close(text, col_open)]
        has_fk = "ForeignKey(" in span
        tables.append(Table(m.group(1), _line(text, m.start()),
                            [Column(m.group(2), _line(text, m.start(2)), has_fk)], created=False))
    return tables, later_fk


EF_CREATE = re.compile(r"CreateTable\(\s*name:\s*\"(\w+)\"")
EF_COLUMN = re.compile(r"(\w+)\s*=\s*table\.Column<")
EF_FK = re.compile(r"table\.ForeignKey\(")
EF_ADD = re.compile(r"AddColumn<[^>]*>\(\s*name:\s*\"(\w+)\"\s*,\s*(?:schema:\s*\"\w+\"\s*,\s*)?table:\s*\"(\w+)\"")
EF_ADD_FK = re.compile(r"AddForeignKey\(")


def parse_ef(text: str) -> tuple[list[Table], set[tuple[str, str]]]:
    tables: list[Table] = []
    for m in EF_CREATE.finditer(text):
        open_idx = text.index("(", m.start())
        body = text[open_idx:_close(text, open_idx) + 1]
        t = Table(m.group(1), _line(text, m.start()))
        t.has_pk = "table.PrimaryKey(" in body
        fk: set[str] = set()
        for fm in EF_FK.finditer(body):
            fo = body.index("(", fm.start())
            span = body[fo:_close(body, fo)]
            col_part = re.search(r"columns?:\s*x\s*=>\s*([^)]*)", span)
            if col_part:
                fk.update(re.findall(r"x\.(\w+)", col_part.group(1)))
        for cm in EF_COLUMN.finditer(body):
            t.columns.append(Column(cm.group(1), _line(text, open_idx + cm.start()), cm.group(1) in fk))
        tables.append(t)
    later_fk = set()
    for fm in EF_ADD_FK.finditer(text):
        fo = text.index("(", fm.start())
        span = text[fo:_close(text, fo)]
        table, column = re.search(r"table:\s*\"(\w+)\"", span), re.search(r"column:\s*\"(\w+)\"", span)
        if table and column:
            later_fk.add((table.group(1), column.group(1)))
    for m in EF_ADD.finditer(text):
        tables.append(Table(m.group(2), _line(text, m.start()),
                            [Column(m.group(1), _line(text, m.start()), False)],
                            created=False))
    return tables, later_fk
