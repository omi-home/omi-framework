"""Database naming and migration table rules."""
import re

from omi_skills.shared.domain.stacks import to_pascal, to_snake, words
from omi_skills.shared.domain.violation import Violation

from .sqlparse import Table, parse_alembic, parse_ef, parse_sql

PARSERS = {".sql": parse_sql, ".py": parse_alembic, ".cs": parse_ef}
SKIP_SUFFIXES = (".Designer.cs", "ModelSnapshot.cs")
BANNED = {"ord", "flg", "amt", "tbl", "mst"}
DB = {
    "postgres": {"rx": re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$"), "case": "snake_case", "fix": to_snake,
                 "pk": "id", "ts": ("created_at", "updated_at")},
    "mssql": {"rx": re.compile(r"^[A-Z][A-Za-z0-9]*$"), "case": "PascalCase", "fix": to_pascal,
              "pk": "Id", "ts": ("CreatedAt", "UpdatedAt")},
}


def _is_reference(name: str, db: str) -> bool:
    if db == "postgres":
        return name.endswith("_id") and name != "id"
    return len(name) > 2 and name.endswith("Id") and name != "Id"


def _name_violation(kind: str, label: str, name: str, db: str, path: str, line: int) -> Violation | None:
    rules = DB[db]
    if not rules["rx"].match(name):
        return Violation("db-name", path, line, f"{kind} '{label}' is not {rules['case']}",
                         f"rename to {rules['fix'](name)}")
    bad = [w for w in words(name) if w in BANNED]
    if bad:
        return Violation("db-name", path, line, f"{kind} '{label}' uses an abbreviation ({', '.join(bad)})",
                         "use full words")
    return None


def check_table(t: Table, db: str, path: str) -> list[Violation]:
    out = []
    if t.created:
        v = _name_violation("table", t.name, t.name, db, path, t.line)
        if v:
            out.append(v)
    for c in t.columns:
        label = f"{t.name}.{c.name}"
        v = _name_violation("column", label, c.name, db, path, c.line)
        if v:
            out.append(v)
        if _is_reference(c.name, db) and not c.has_fk and not c.not_fk:
            out.append(Violation("db-fk", path, c.line, f"{label} looks like a reference but has no foreign key",
                                 "add REFERENCES <table>(id) / a FOREIGN KEY constraint, "
                                 'or say "not a foreign key: <reason>" in the column\'s comment'))
    if t.created:
        rules = DB[db]
        if not t.has_pk:
            out.append(Violation("db-table", path, t.line, f"table '{t.name}' has no primary key",
                                 f"add a primary key ({rules['pk']})"))
        names = {c.name for c in t.columns}
        missing = [ts for ts in rules["ts"] if ts not in names]
        if missing:
            out.append(Violation("db-table", path, t.line, f"table '{t.name}' lacks {' and '.join(missing)}",
                                 f"add {' and '.join(missing)}"))
    return out
