"""Print the Mermaid erDiagram of a project's database, so docs are drawn by a script.

python omi_db_docs.py [--root DIR] [--app PATH] [--tables a,b,...] [--list]

Reads a database project's table files (or a backend's migrations), merges later ADD
COLUMN and foreign keys, and prints a ```mermaid block for docs/<feature>.md.
--tables keeps only those entities but keeps their relationships; --list prints table names.
Exit 2 with one line on an invalid config or when no app has a database.
"""
import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from omi_skills.shared.domain.config import App, ConfigError  # noqa: E402
from omi_skills.shared.adapters.settings_file import load_config  # noqa: E402
from omi_skills.database.adapters.migration_files import MigrationFiles  # noqa: E402
from omi_skills.database.domain.sqlparse import Column  # noqa: E402
from omi_skills.database.domain.table_rules import PARSERS  # noqa: E402


def schema(root: Path, app: App) -> dict[str, list[Column]]:
    """Tables in file order, keyed by unquoted name without schema.

    shortcut: DROP and RENAME are not read; add them when a legacy project's diagram shows stale tables.
    """
    tables: dict[str, list[Column]] = {}
    later_fk = []
    files = MigrationFiles()
    for rel in files.migration_files(root, app):
        parsed, fks = PARSERS[Path(rel).suffix](files.read(root, rel))
        later_fk.extend(fks)
        for t in parsed:
            if t.created:
                tables[t.name] = list(t.columns)
            else:
                tables.setdefault(t.name, []).extend(t.columns)
    for table, column, ref in later_fk:
        for c in tables.get(table, []):
            if c.name == column:
                c.has_fk, c.ref = True, c.ref or ref
    return tables


def _type(sql_type: str) -> str:
    word = re.split(r"[\s(]", sql_type.strip(), maxsplit=1)[0].lower()
    return word or "unknown"


def er_diagram(tables: dict[str, list[Column]], only: set[str] | None = None) -> str:
    """shortcut: every relationship is ||--o{ (no nullability or 1:1 detection), add when a user asks."""
    lines = ["```mermaid", "erDiagram"]
    for name, cols in tables.items():
        if only is not None and name not in only:
            continue
        lines.append(f"    {name} {{")
        for c in cols:
            key = " PK" if c.name.lower() == "id" else " FK" if c.has_fk else ""
            lines.append(f"        {_type(c.sql_type)} {c.name}{key}")
        lines.append("    }")
    for name, cols in tables.items():
        for c in cols:
            if c.ref and (only is None or name in only or c.ref in only):
                lines.append(f'    {c.ref} ||--o{{ {name} : "{c.name}"')
    lines.append("```")
    return "\n".join(lines)


def _pick(cfg, wanted: str | None) -> App:
    apps = [a for a in cfg.apps if a.database and a.migrations]
    if wanted is not None:
        path = wanted.replace("\\", "/").removeprefix("./").strip("/") or "."
        for a in apps:
            if a.path == path:
                return a
        raise ConfigError(f"no app with a database at '{path}'")
    projects = [a for a in apps if a.stack == "database"]
    candidates = projects or apps
    if not candidates:
        raise ConfigError("no app with a database in .omi/omi-setting.json (skills)")
    if len(candidates) > 1:
        raise ConfigError(f"several apps with a database ({', '.join(a.path for a in candidates)}); pass --app")
    return candidates[0]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omi_db_docs", description="Print the erDiagram of the project's database.")
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--app", help="app path, when more than one app has a database")
    p.add_argument("--tables", help="comma-separated tables to draw (relationships to others are kept)")
    p.add_argument("--list", action="store_true", help="print table names only")
    args = p.parse_args(argv)
    root = Path(args.root)
    try:
        cfg = load_config(root)
        if cfg is None:
            raise ConfigError(f"no .omi/omi-setting.json (skills) in {root}")
        app = _pick(cfg, args.app)
    except ConfigError as e:
        print(f"omi_db_docs: {e}", file=sys.stderr)
        return 2
    tables = schema(root, app)
    if args.list:
        for name in tables:
            print(name)
        return 0
    only = {t.strip() for t in args.tables.split(",") if t.strip()} if args.tables else None
    print(er_diagram(tables, only))
    return 0


if __name__ == "__main__":
    sys.exit(main())
