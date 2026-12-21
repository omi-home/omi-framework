"""Database projects (spec 6.9): <schema>/<Type>/<Name>.sql, one object per file, the Postgres entry file.

Table rules (db-name, db-fk, db-table, db-docs) run in omi_skills.database.domain.table_rules on the table files.
"""
import re

from omi_skills.database.domain.sqlparse import (
    IDENT,
    parse_sql,
    strip_sql_comments,
    unquote,
)
from omi_skills.database.domain.table_rules import DB
from omi_skills.shared.domain.violation import Violation

OBJECT = re.compile(
    rf"\bCREATE\s+(?:OR\s+(?:ALTER|REPLACE)\s+)?(?:MATERIALIZED\s+)?"
    rf"(?:TABLE|VIEW|PROCEDURE|PROC|FUNCTION|TYPE|SEQUENCE)\s+(?:IF\s+NOT\s+EXISTS\s+)?({IDENT})",
    re.I,
)
OUTSIDE = "outside <schema>/<Type>/<Name>.sql"
ENTRY = "schema.sql"
ENTRY_ORDER = ("types", "sequences", "functions", "procedures", "tables", "views")
SIGNATURE_END = re.compile(r"\bAS\b|\$\$|\bBEGIN\s+ATOMIC\b", re.I)


def name_ok(name: str, db: str) -> bool:
    return bool(DB[db]["rx"].match(name))


def object_violations(app, rel: str, text: str) -> list[Violation]:
    path = app.project_path(rel)
    stem = rel.rsplit("/", 1)[-1][: -len(".sql")]
    names = [unquote(match.group(1)) for match in OBJECT.finditer(strip_sql_comments(text))]
    out = []
    if names and names[0] != stem:
        out.append(Violation("naming", path, None, f"file name ≠ object name {names[0]}",
                             f"rename to {names[0]}.sql"))
    if len(names) > 1:
        out.append(Violation("layout", path, None, "one object per file",
                             f"move {', '.join(names[1:])} into its own file"))
    if not name_ok(stem, app.database):
        out.append(Violation("naming", path, None, f"'{stem}' is not {DB[app.database]['case']}",
                             f"rename to {DB[app.database]['fix'](stem)}.sql"))
    return out


def object_files(files, cfg, app) -> list[str]:
    """App-relative paths of `.sql` files in a type folder or a free folder."""
    return sorted(files.files(cfg, app, (".sql",)))


def _topo(rels: list[str], deps: dict[str, set[str]], name_of: dict[str, str]) -> list[str]:
    """Dependencies first, ties by path. A cycle keeps path order after a `-- cycle:` line
    (pgschema then reports what is missing)."""
    done: list[str] = []
    remaining = sorted(rels)
    while remaining:
        ready = [rel for rel in remaining if deps[rel] <= set(done)]
        if not ready:
            return done + ["-- cycle: " + ", ".join(name_of[r] for r in remaining)] + remaining
        done.append(ready[0])
        remaining.remove(ready[0])
    return done


def _stem(rel: str) -> str:
    return rel.rsplit("/", 1)[-1][: -len(".sql")]


def _mentions(text: str, names: set[str]) -> set[str]:
    words = set(re.findall(r"\w+", strip_sql_comments(text)))
    return names & words


def order_entry(texts: dict[str, str]) -> list[str]:
    """Lines for the Postgres `schema.sql`, in an order pgschema can load (checked with 1.15):
    types, sequences; functions and procedures (a table's trigger needs its function first);
    tables in foreign-key order; functions and procedures whose signature names a table
    (`RETURNS SETOF orders` needs the table first); views, each after the views it reads;
    then `security/`. Never `scripts/`.

    shortcut: objects are matched by name across schemas; qualify if two schemas share a name.
    """
    by_kind: dict[str, list[str]] = {key: [] for key in ENTRY_ORDER}
    security = []
    for rel in sorted(texts):
        parts = rel.split("/")
        if len(parts) == 3 and parts[1] in by_kind:
            by_kind[parts[1]].append(rel)
        elif parts[0] == "security":
            security.append(rel)

    name_of, refs = {}, {}
    for rel in by_kind["tables"]:
        tables, later_fk = parse_sql(texts[rel])
        created = [table for table in tables if table.created]
        name_of[rel] = created[0].name if created else _stem(rel)
        refs[rel] = ({column.ref for table in tables for column in table.columns if column.ref}
                     | {ref for _, _, ref in later_fk if ref})
    table_rel = {name: rel for rel, name in name_of.items()}
    deps = {rel: {table_rel[ref] for ref in refs[rel] if ref in table_rel} - {rel}
            for rel in by_kind["tables"]}
    tables = _topo(by_kind["tables"], deps, name_of)

    early, late = [], []
    for rel in sorted(by_kind["functions"] + by_kind["procedures"], key=lambda path: (path.split("/")[1], path)):
        body = strip_sql_comments(texts[rel])
        match = SIGNATURE_END.search(body)
        (late if _mentions(body[:match.start()] if match else body, set(table_rel)) else early).append(rel)

    view_rel = {_stem(rel): rel for rel in by_kind["views"]}
    view_deps = {rel: {view_rel[name] for name in _mentions(texts[rel], set(view_rel))} - {rel}
                 for rel in by_kind["views"]}
    views = _topo(by_kind["views"], view_deps, {rel: _stem(rel) for rel in by_kind["views"]})

    ordered = (sorted(by_kind["types"]) + sorted(by_kind["sequences"]) + early + tables + late + views
               + sorted(security))
    return [rel if rel.startswith("--") else f"\\i {rel}" for rel in ordered]
