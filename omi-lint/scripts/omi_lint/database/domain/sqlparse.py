"""Regex-level extraction of tables and columns from migrations (SQL, Alembic, EF Core).

Not a SQL parser: enough to read names, types, primary keys and foreign keys (spec 6.7 rule 3).
Each parser returns (tables, (table, column, referenced table) triples given a foreign key by a
later ALTER), so the caller can match those across every migration file.
"""
import re
from dataclasses import dataclass, field


@dataclass
class Column:
    name: str
    line: int
    has_fk: bool
    sql_type: str = ""
    ref: str | None = None  # referenced table, unquoted, without schema
    not_fk: bool = False  # the column's comment says "not a foreign key: <reason>"


@dataclass
class Table:
    name: str
    line: int
    columns: list[Column] = field(default_factory=list)
    created: bool = True
    has_pk: bool = False


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _close(text: str, open_idx: int, escapes: bool = False) -> int:
    """Index of the parenthesis closing the one at open_idx (skips quoted strings)."""
    depth, quote = 0, None
    i = open_idx
    while i < len(text):
        c = text[i]
        i += 1
        if quote:
            if escapes and c == "\\":
                i += 1  # skip the escaped character
            elif c == quote:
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


def strip_sql_comments(text: str) -> str:
    return re.sub(r"--[^\n]*|/\*.*?\*/", _blank, text, flags=re.S)


def _strip_comments_outside_strings(text: str) -> str:
    """strip_sql_comments, but `--` and `/*` inside a '...' literal stay."""
    return re.sub(r"('(?:[^']|'')*')|--[^\n]*|/\*.*?\*/", lambda m: m.group(1) or _blank(m), text, flags=re.S)


def unquote(ident: str) -> str:
    return re.sub(r'["`\[\]]', "", ident).split(".")[-1]


IDENT_PART = r'[\w"`\[\]]+'
IDENT = r'(?:[\w"`\[\]]+\.)?[\w"`\[\]]+'
CONSTRAINT_WORDS = {"CONSTRAINT", "PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "INDEX", "KEY", "EXCLUDE"}
CREATE_SQL = re.compile(rf"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?({IDENT})\s*\(", re.I)
ADD_SQL = re.compile(
    rf"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?({IDENT})\s+ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?({IDENT})([^;]*)",
    re.I,
)
ALTER_FK_SQL = re.compile(
    rf"ALTER\s+TABLE\s+(?:ONLY\s+)?({IDENT})\s+ADD\s+(?:CONSTRAINT\s+{IDENT}\s+)?FOREIGN\s+KEY\s*\(([^)]*)\)"
    rf"(?:\s*REFERENCES\s+({IDENT}))?", re.I
)
FK_COLS = re.compile(rf"FOREIGN\s+KEY\s*\(([^)]*)\)(?:\s*REFERENCES\s+({IDENT}))?", re.I)
REFERENCES = re.compile(rf"REFERENCES\s+({IDENT})", re.I)
SQL_TYPE = re.compile(r'\s*([\w\[\]"]+(?:\s*\([^)]*\))?)')
DROP_TABLE_SQL = re.compile(rf"DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?({IDENT}(?:\s*,\s*{IDENT})*)", re.I)
RENAME_TO_SQL = re.compile(rf"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?({IDENT})\s+RENAME\s+TO\s+({IDENT})", re.I)
SP_RENAME_SQL = re.compile(r"EXEC(?:UTE)?\s+(?:sys\.)?sp_rename\s+N?'([^']*)'\s*,\s*N?'([^']*)'(?!\s*,)", re.I)


NOT_FK = re.compile(r"not\s+a\s+foreign\s+key\s*:\s*\S", re.I)
COMMENT_COLUMN = re.compile(rf"COMMENT\s+ON\s+COLUMN\s+((?:{IDENT_PART}\.){{1,2}}{IDENT_PART})\s+IS\s+'((?:[^']|'')*)'", re.I)


def says_not_fk(comment: str) -> bool:
    return bool(NOT_FK.search(comment))


def declared_not_fk(text: str) -> set[tuple[str, str]]:
    """(table, column) pairs whose COMMENT ON COLUMN says "not a foreign key: <reason>".

    shortcut: MS_Description in raw SQL is not read, add it when a SQL Server project with .sql migrations needs it.
    """
    out = set()
    for m in COMMENT_COLUMN.finditer(_strip_comments_outside_strings(text)):
        if says_not_fk(m.group(2).replace("''", "'")):
            parts = [unquote(p) for p in m.group(1).split(".")]
            out.add((parts[-2], parts[-1]))
    return out


def _sql_type(rest: str) -> str:
    """The type right after a column name: `numeric(12,2)`, `NVARCHAR(MAX)`, `bigint`."""
    m = SQL_TYPE.match(rest)
    if not m or m.group(1).upper() in {"NOT", "NULL", "PRIMARY", "REFERENCES", "DEFAULT", "CONSTRAINT"}:
        return ""
    return re.sub(r'[\[\]"\s]', "", m.group(1))


def _sql_ref(text: str) -> str | None:
    m = REFERENCES.search(text)
    return unquote(m.group(1)) if m else None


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
    return [unquote(c.strip()) for c in raw.split(",") if c.strip()]


def parse_sql(text: str) -> tuple[list[Table], set[tuple[str, str, str | None]]]:
    text = strip_sql_comments(text)
    tables: list[Table] = []
    for m in CREATE_SQL.finditer(text):
        open_idx = m.end() - 1
        close = _close(text, open_idx)
        t = Table(unquote(m.group(1)), line_of(text, m.start()))
        fk: dict[str, str | None] = {}
        for part, pos in _split_top(text[open_idx + 1:close], open_idx + 1):
            stripped = part.strip()
            if not stripped:
                continue
            upper = stripped.upper()
            if "PRIMARY KEY" in upper:
                t.has_pk = True
            if stripped.split()[0].upper() in CONSTRAINT_WORDS:
                for cols, ref in FK_COLS.findall(stripped):
                    fk.update(dict.fromkeys(_cols(cols), unquote(ref) if ref else None))
                continue
            lead = len(part) - len(part.lstrip())
            name = stripped.split()[0]
            rest = stripped[len(name):]
            t.columns.append(Column(unquote(name), line_of(text, pos + lead), "REFERENCES" in upper,
                                    _sql_type(rest), _sql_ref(rest)))
        for c in t.columns:
            if c.name in fk:
                c.has_fk, c.ref = True, c.ref or fk[c.name]
        tables.append(t)
    later_fk = {(unquote(m.group(1)), c, unquote(m.group(3)) if m.group(3) else None)
                for m in ALTER_FK_SQL.finditer(text) for c in _cols(m.group(2))}
    for m in ADD_SQL.finditer(text):
        col = unquote(m.group(2))
        if col.upper() in CONSTRAINT_WORDS:
            continue
        table = unquote(m.group(1))
        # shortcut: only the first column of a multi-column ADD is read; parse the list if MSSQL users hit it.
        rest = m.group(3)
        col_obj = Column(col, line_of(text, m.start(2)), "REFERENCES" in rest.upper(), _sql_type(rest), _sql_ref(rest))
        tables.append(Table(table, line_of(text, m.start()), [col_obj], created=False))
    return tables, later_fk


def _string_spans(text: str) -> list[tuple[int, int]]:
    """Spans of the '...' literals of `text`, '' inside one an escape."""
    spans, start, i = [], None, 0
    while i < len(text):
        if start is None:
            if text[i] == "'":
                start = i
        elif text[i] == "'":
            if text[i + 1:i + 2] == "'":
                i += 1
            else:
                spans.append((start, i + 1))
                start = None
        i += 1
    return spans


def _table_moves(sql: str) -> list[tuple[int, str, str, str]]:
    """(position, 'add' | 'drop' | 'rename', name, new name) per statement of `sql`, in text order.

    Comments and string literals are not statements.
    """
    text = _strip_comments_outside_strings(sql)
    spans = _string_spans(text)

    def real(m: re.Match) -> bool:
        return not any(start <= m.start() < end for start, end in spans)

    moves = [(m.start(), "add", unquote(m.group(1)).lower(), "") for m in CREATE_SQL.finditer(text) if real(m)]
    moves += [(m.start(), "drop", unquote(name.strip()).lower(), "")
              for m in DROP_TABLE_SQL.finditer(text) if real(m) for name in m.group(1).split(",")]
    moves += [(m.start(), "rename", unquote(m.group(1)).lower(), unquote(m.group(2)).lower())
              for pattern in (RENAME_TO_SQL, SP_RENAME_SQL) for m in pattern.finditer(text) if real(m)]
    moves.sort()
    return moves


# shortcut: CREATE TABLE ... AS SELECT (no column list) is not read; add a plain-name regex when a migration uses it.
def tables_left(sql: str, before: set[str] = frozenset()) -> set[str]:
    """The table names after the statements of `sql` ran in order on `before`, lower case,
    without schema and quotes. CREATE TABLE adds, DROP TABLE removes, a rename replaces
    when the old name is there; a rename of a column changes nothing.
    """
    tables = {name.lower() for name in before}
    for _, kind, name, new in _table_moves(sql):
        if kind == "add":
            tables.add(name)
        elif kind == "drop":
            tables.discard(name)
        elif name in tables:
            tables.remove(name)
            tables.add(new)
    return tables


def tables_gone(sql: str) -> set[str]:
    """The names the statements of `sql` drop or rename away, lower case."""
    return {name for _, kind, name, _ in _table_moves(sql) if kind != "add"}


ALEMBIC_CREATE = re.compile(r"op\.create_table\(\s*[\"'](\w+)[\"']")
ALEMBIC_COLUMN = re.compile(r"(?:sa\.)?Column\(\s*[\"'](\w+)[\"']")
ALEMBIC_ADD = re.compile(r"op\.add_column\(\s*[\"'](\w+)[\"']\s*,\s*(?:sa\.)?Column\(\s*[\"'](\w+)[\"']")
ALEMBIC_FK_CONSTRAINT = re.compile(r"ForeignKeyConstraint\(\s*\[([^\]]*)\](?:\s*,\s*\[([^\]]*)\])?")
ALEMBIC_CREATE_FK = re.compile(
    r"op\.create_foreign_key\([^,]*,\s*[\"'](\w+)[\"']\s*,\s*[\"'](\w+)[\"']\s*,\s*\[([^\]]*)\]"
)
ALEMBIC_TYPE = re.compile(r"\(\s*[\"']\w+[\"']\s*,\s*(?:\w+\.)*([A-Z]\w*)")
PY_STRING = r""""(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'"""
ALEMBIC_COMMENT = re.compile(rf"comment\s*=\s*(?:\(\s*)?((?:(?:{PY_STRING})\s*)+)")  # adjacent literals are one string
ALEMBIC_FK_TARGET = re.compile(r"ForeignKey\(\s*[\"']([\w.]+)[\"']")


def _alembic_type(span: str) -> str:
    m = ALEMBIC_TYPE.match(span)
    return m.group(1) if m and m.group(1) != "ForeignKey" else ""


def _alembic_not_fk(span: str) -> bool:
    m = ALEMBIC_COMMENT.search(span)
    return bool(m and says_not_fk("".join(lit[1:-1] for lit in re.findall(PY_STRING, m.group(1)))))


def _alembic_ref(target: str) -> str | None:
    """`customers.id` or `shop.customers.id` -> `customers`."""
    parts = target.split(".")
    return parts[-2] if len(parts) >= 2 else None


def _quoted(raw: str) -> list[str]:
    return re.findall(r"[\"'](\w+)[\"']", raw)


def _quoted_dotted(raw: str) -> list[str]:
    return re.findall(r"[\"']([\w.]+)[\"']", raw or "")


def parse_alembic(text: str) -> tuple[list[Table], set[tuple[str, str, str | None]]]:
    tables: list[Table] = []
    for m in ALEMBIC_CREATE.finditer(text):
        open_idx = text.index("(", m.start())
        body = text[open_idx:_close(text, open_idx, escapes=True) + 1]
        t = Table(m.group(1), line_of(text, m.start()))
        t.has_pk = "PrimaryKeyConstraint" in body
        fk: dict[str, str | None] = {}
        for raw_cols, raw_targets in ALEMBIC_FK_CONSTRAINT.findall(body):
            targets = _quoted_dotted(raw_targets)
            ref = _alembic_ref(targets[0]) if targets else None
            fk.update(dict.fromkeys(_quoted(raw_cols), ref))
        for cm in ALEMBIC_COLUMN.finditer(body):
            col_open = body.index("(", cm.start())
            span = body[col_open:_close(body, col_open, escapes=True)]
            t.has_pk = t.has_pk or "primary_key=True" in span
            target = ALEMBIC_FK_TARGET.search(span)
            ref = _alembic_ref(target.group(1)) if target else fk.get(cm.group(1))
            t.columns.append(Column(cm.group(1), line_of(text, open_idx + cm.start()),
                                    "ForeignKey(" in span or cm.group(1) in fk, _alembic_type(span), ref,
                                    _alembic_not_fk(span)))
        tables.append(t)
    later_fk = {(m.group(1), c, m.group(2)) for m in ALEMBIC_CREATE_FK.finditer(text) for c in _quoted(m.group(3))}
    for m in ALEMBIC_ADD.finditer(text):
        col_open = text.rindex("Column(", m.start(), m.start(2)) + len("Column")
        span = text[col_open:_close(text, col_open, escapes=True)]
        target = ALEMBIC_FK_TARGET.search(span)
        col = Column(m.group(2), line_of(text, m.start(2)), "ForeignKey(" in span, _alembic_type(span),
                     _alembic_ref(target.group(1)) if target else None, _alembic_not_fk(span))
        tables.append(Table(m.group(1), line_of(text, m.start()), [col], created=False))
    return tables, later_fk


EF_CREATE = re.compile(r"CreateTable\(\s*name:\s*\"(\w+)\"")
EF_COLUMN = re.compile(r"(\w+)\s*=\s*table\.Column<([^>]*)>")
EF_FK = re.compile(r"table\.ForeignKey\(")
EF_ADD = re.compile(
    r"AddColumn<([^>]*)>\(\s*name:\s*\"(\w+)\"\s*,\s*(?:schema:\s*\"\w+\"\s*,\s*)?table:\s*\"(\w+)\""
)
EF_ADD_FK = re.compile(r"AddForeignKey\(")
EF_TYPE = re.compile(r"type:\s*\"([^\"]+)\"")
EF_COMMENT = re.compile(r'comment:\s*"((?:[^"\\]|\\.)*)"')
EF_PRINCIPAL = re.compile(r"principalTable:\s*\"(\w+)\"")


def _ef_not_fk(span: str) -> bool:
    m = EF_COMMENT.search(span)
    return bool(m and says_not_fk(m.group(1)))


def _ef_type(span: str, generic: str) -> str:
    m = EF_TYPE.search(span)
    return m.group(1) if m else generic.strip().rstrip("?")


def parse_ef(text: str) -> tuple[list[Table], set[tuple[str, str, str | None]]]:
    tables: list[Table] = []
    for m in EF_CREATE.finditer(text):
        open_idx = text.index("(", m.start())
        body = text[open_idx:_close(text, open_idx, escapes=True) + 1]
        t = Table(m.group(1), line_of(text, m.start()))
        t.has_pk = "table.PrimaryKey(" in body
        fk: dict[str, str | None] = {}
        for fm in EF_FK.finditer(body):
            fo = body.index("(", fm.start())
            span = body[fo:_close(body, fo, escapes=True)]
            col_part = re.search(r"columns?:\s*x\s*=>\s*([^)]*)", span)
            principal = EF_PRINCIPAL.search(span)
            if col_part:
                fk.update(dict.fromkeys(re.findall(r"x\.(\w+)", col_part.group(1)),
                                        principal.group(1) if principal else None))
        for cm in EF_COLUMN.finditer(body):
            co = body.index("(", cm.end() - 1)
            span = body[co:_close(body, co, escapes=True)]
            t.columns.append(Column(cm.group(1), line_of(text, open_idx + cm.start()), cm.group(1) in fk,
                                    _ef_type(span, cm.group(2)), fk.get(cm.group(1)), _ef_not_fk(span)))
        tables.append(t)
    later_fk = set()
    for fm in EF_ADD_FK.finditer(text):
        fo = text.index("(", fm.start())
        span = text[fo:_close(text, fo, escapes=True)]
        table, column = re.search(r"table:\s*\"(\w+)\"", span), re.search(r"column:\s*\"(\w+)\"", span)
        principal = EF_PRINCIPAL.search(span)
        if table and column:
            later_fk.add((table.group(1), column.group(1), principal.group(1) if principal else None))
    for m in EF_ADD.finditer(text):
        ao = text.index("(", m.end(1))
        span = text[ao:_close(text, ao, escapes=True)]
        tables.append(Table(m.group(3), line_of(text, m.start()),
                            [Column(m.group(2), line_of(text, m.start()), False, _ef_type(span, m.group(1)),
                                    not_fk=_ef_not_fk(span))],
                            created=False))
    return tables, later_fk
