"""Rules 3-4 of spec 6.7 (and 6.6): database names, foreign keys, required columns, docs kept in step."""
import hashlib
import os
import re
from fnmatch import fnmatchcase
from pathlib import Path

from omi_skills.shared.adapters import state_store as store
from omi_skills.shared.domain.violation import Violation
from omi_skills.shared.domain.stacks import to_pascal, to_snake, words
from .sqlparse import Table, parse_alembic, parse_ef, parse_sql
from omi_skills.shared.domain.stacks import to_pascal, to_snake, words

PARSERS = {".sql": parse_sql, ".py": parse_alembic, ".cs": parse_ef}
SKIP_SUFFIXES = (".Designer.cs", "ModelSnapshot.cs")
BANNED = {"ord", "flg", "amt", "tbl", "mst"}
DB = {
    "postgres": {"rx": re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$"), "case": "snake_case", "fix": to_snake,
                 "pk": "id", "ts": ("created_at", "updated_at")},
    "mssql": {"rx": re.compile(r"^[A-Z][A-Za-z0-9]*$"), "case": "PascalCase", "fix": to_pascal,
              "pk": "Id", "ts": ("CreatedAt", "UpdatedAt")},
}


def migration_files(root: Path, app) -> list[Path]:
    base = root / app.path
    out = []
    glob = app.migrations.rstrip("/")
    if app.stack == "database":
        # Not Path.glob: on Windows it ignores case, and `public/Tables/` is not a `tables/` folder.
        found = (Path(d) / f for d, _, files in os.walk(base) for f in files)
        candidates = [p for p in found if fnmatchcase(p.relative_to(base).as_posix(), glob + "/*")]
    else:
        candidates = base.glob(glob + "/**/*")
    for p in candidates:
        if p.is_file() and p.suffix in PARSERS and not p.name.endswith(SKIP_SUFFIXES) and p.name != "__init__.py":
            out.append(p)
    return sorted(out)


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
        if _is_reference(c.name, db) and not c.has_fk:
            out.append(Violation("db-fk", path, c.line, f"{label} looks like a reference but has no foreign key",
                                 "add REFERENCES <table>(id) / a FOREIGN KEY constraint"))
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


def _hashes(root: Path, files) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha1(p.read_bytes()).hexdigest() for p in files}


def _doc_hashes(root: Path, app) -> dict[str, str]:
    return _hashes(root, sorted((root / app.path / app.docs_dir()).glob("*.md")))


def accept_docs_state(cfg) -> None:
    """--write-baseline: take today's migrations and docs as in step. db-docs is not
    baselined by key, or a later edit to the same migration would stay hidden."""
    state = store.load_state(cfg.root)
    for app in cfg.apps:
        if app.database and app.migrations:
            state.setdefault("apps", {})[app.path] = {
                "migrations": _hashes(cfg.root, migration_files(cfg.root, app)),
                "docs": _doc_hashes(cfg.root, app)}
    store.save_state(cfg.root, state)


def _docs_rule(cfg, app, migs: list[Path], state: dict) -> tuple[list[Violation], bool]:
    """Return (violations, state changed)."""
    root = cfg.root
    mig_h = _hashes(root, migs)
    doc_h = _doc_hashes(root, app)
    prev = state.setdefault("apps", {}).get(app.path)
    if prev is None:
        state["apps"][app.path] = {"migrations": mig_h, "docs": doc_h}
        return [], True
    changed = [m for m, h in mig_h.items() if prev.get("migrations", {}).get(m) != h]
    docs_changed = doc_h != prev.get("docs", {})
    if changed and not docs_changed:
        docs = app.docs_dir()
        fix = f"update {app.project_path(docs)}/<feature>.md (erDiagram + one line per table)"
        problem = ("table change without a docs update" if app.stack == "database"
                   else "schema migration without a docs/database update")
        return [Violation("db-docs", m, None, problem, fix) for m in changed], False
    if not docs_changed:
        return [], False
    # Record docs-only edits too, or a later migration passes on this old docs change.
    state["apps"][app.path] = {"migrations": mig_h, "docs": doc_h}
    return [], True


def check_migrations(cfg, update_state: bool = True) -> list[Violation]:
    out: list[Violation] = []
    state = store.load_state(cfg.root)
    dirty = False
    for app in cfg.apps:
        if not app.database or not app.migrations:
            continue
        migs = migration_files(cfg.root, app)
        parsed, later_fk = [], set()
        for f in migs:
            tables, fks = PARSERS[f.suffix](f.read_text(encoding="utf-8", errors="replace"))
            parsed.append((f.relative_to(cfg.root).as_posix(), tables))
            later_fk |= {(t, c) for t, c, _ in fks}
        for path, tables in parsed:  # a foreign key may be added in a later migration file
            for t in tables:
                for c in t.columns:
                    c.has_fk = c.has_fk or (t.name, c.name) in later_fk
                out.extend(check_table(t, app.database, path))
        vs, changed = _docs_rule(cfg, app, migs, state)
        out.extend(vs)
        dirty = dirty or changed
    if dirty and update_state:
        store.save_state(cfg.root, state)
    return out
