"""Database projects (spec 6.9): <schema>/<Type>/<Name>.sql, one object per file, the Postgres entry file.

Table rules (db-name, db-fk, db-table, db-docs) run in migrations.py on the table files.
"""
import re

from omi_skills.database.domain.sqlparse import (
    IDENT,
    parse_sql,
    strip_sql_comments as _strip_sql_comments,
    unquote as _unquote,
)
from omi_skills.database.domain.table_rules import DB
from omi_skills.shared.domain.violation import Violation
from omi_skills.shared.adapters.file_walk import iter_files
from omi_skills.shared.domain.stacks import DB_FOLDERS, DB_FREE_FOLDERS, STACKS
from omi_skills.shared.domain.stacks import DB_FOLDERS, DB_FREE_FOLDERS, STACKS
from omi_skills.shared.adapters.file_walk import iter_files


OBJECT = re.compile(
    rf"\bCREATE\s+(?:OR\s+(?:ALTER|REPLACE)\s+)?(?:MATERIALIZED\s+)?"
    rf"(?:TABLE|VIEW|PROCEDURE|PROC|FUNCTION|TYPE|SEQUENCE)\s+(?:IF\s+NOT\s+EXISTS\s+)?({IDENT})",
    re.I,
)
OUTSIDE = "outside <schema>/<Type>/<Name>.sql"
ENTRY = "schema.sql"
ENTRY_ORDER = ("types", "sequences", "functions", "procedures", "tables", "views")


def _name_ok(name: str, db: str) -> bool:
    return bool(DB[db]["rx"].match(name))


def _object_file(app, rel: str, text: str) -> list[Violation]:
    path = app.project_path(rel)
    stem = rel.rsplit("/", 1)[-1][: -len(".sql")]
    names = [_unquote(m.group(1)) for m in OBJECT.finditer(_strip_sql_comments(text))]
    out = []
    if names and names[0] != stem:
        out.append(Violation("naming", path, None, f"file name ≠ object name {names[0]}",
                             f"rename to {names[0]}.sql"))
    if len(names) > 1:
        out.append(Violation("layout", path, None, "one object per file",
                             f"move {', '.join(names[1:])} into its own file"))
    if not _name_ok(stem, app.database):
        out.append(Violation("naming", path, None, f"'{stem}' is not {DB[app.database]['case']}",
                             f"rename to {DB[app.database]['fix'](stem)}.sql"))
    return out


def object_files(cfg, app) -> list[str]:
    """App-relative paths of `.sql` files in a type folder or a free folder."""
    return sorted(iter_files(cfg, app, (".sql",)))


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
    words = set(re.findall(r"\w+", _strip_sql_comments(text)))
    return names & words


SIGNATURE_END = re.compile(r"\bAS\b|\$\$|\bBEGIN\s+ATOMIC\b", re.I)


def entry_lines(cfg, app) -> list[str]:
    """Lines for the Postgres `schema.sql`, in an order pgschema can load (checked with 1.15):
    types, sequences; functions and procedures (a table's trigger needs its function first);
    tables in foreign-key order; functions and procedures whose signature names a table
    (`RETURNS SETOF orders` needs the table first); views, each after the views it reads;
    then `security/`. Never `scripts/`.

    shortcut: objects are matched by name across schemas; qualify if two schemas share a name.
    """
    by_kind: dict[str, list[str]] = {k: [] for k in ENTRY_ORDER}
    security = []
    for rel in object_files(cfg, app):
        parts = rel.split("/")
        if len(parts) == 3 and parts[1] in by_kind:
            by_kind[parts[1]].append(rel)
        elif parts[0] == "security":
            security.append(rel)
    text = {rel: (cfg.root / app.project_path(rel)).read_text(encoding="utf-8", errors="replace")
            for rels in by_kind.values() for rel in rels}

    name_of, refs = {}, {}
    for rel in by_kind["tables"]:
        tables, later_fk = parse_sql(text[rel])
        created = [t for t in tables if t.created]
        name_of[rel] = created[0].name if created else _stem(rel)
        refs[rel] = {c.ref for t in tables for c in t.columns if c.ref} | {r for _, _, r in later_fk if r}
    table_rel = {name: rel for rel, name in name_of.items()}
    deps = {rel: {table_rel[r] for r in refs[rel] if r in table_rel} - {rel} for rel in by_kind["tables"]}
    tables = _topo(by_kind["tables"], deps, name_of)

    early, late = [], []
    for rel in sorted(by_kind["functions"] + by_kind["procedures"], key=lambda r: (r.split("/")[1], r)):
        body = _strip_sql_comments(text[rel])
        m = SIGNATURE_END.search(body)
        (late if _mentions(body[: m.start()] if m else body, set(table_rel)) else early).append(rel)

    view_rel = {_stem(rel): rel for rel in by_kind["views"]}
    view_deps = {rel: {view_rel[n] for n in _mentions(text[rel], set(view_rel))} - {rel} for rel in by_kind["views"]}
    views = _topo(by_kind["views"], view_deps, {rel: _stem(rel) for rel in by_kind["views"]})

    ordered = (sorted(by_kind["types"]) + sorted(by_kind["sequences"]) + early + tables + late + views
               + sorted(security))
    return [rel if rel.startswith("--") else f"\\i {rel}" for rel in ordered]


def _entry_rule(cfg, app) -> list[Violation]:
    path = app.project_path(ENTRY)
    entry = cfg.root / path
    if not entry.is_file():
        return [Violation("db-entry", path, None, "schema.sql is missing", "run omi_db_entry.py")]
    def includes(lines):
        return [ln.strip() for ln in lines if ln.strip().startswith("\\i ")]

    if includes(entry.read_text(encoding="utf-8", errors="replace").splitlines()) != includes(entry_lines(cfg, app)):
        return [Violation("db-entry", path, None, "schema.sql does not list the object files in load order",
                          "run omi_db_entry.py")]
    return []


def check_dbproject(cfg) -> list[Violation]:
    out: list[Violation] = []
    for app in cfg.apps:
        if app.stack != "database":
            continue
        folders, free = DB_FOLDERS, DB_FREE_FOLDERS
        bad_schemas = set()
        for rel in object_files(cfg, app):
            parts = rel.split("/")
            if parts[0] in free or rel == ENTRY:
                continue
            if len(parts) != 3 or parts[1] not in folders:
                out.append(Violation("layout", app.project_path(rel), None, OUTSIDE, STACKS["database"].fix))
                continue
            if not _name_ok(parts[0], app.database) and parts[0] not in bad_schemas:
                bad_schemas.add(parts[0])
                out.append(Violation("naming", app.project_path(parts[0]), None,
                                     f"schema folder '{parts[0]}' is not {DB[app.database]['case']}",
                                     f"rename to {DB[app.database]['fix'](parts[0])}"))
            text = (cfg.root / app.project_path(rel)).read_text(encoding="utf-8", errors="replace")
            out.extend(_object_file(app, rel, text))
        out.extend(_entry_rule(cfg, app))
    return out

