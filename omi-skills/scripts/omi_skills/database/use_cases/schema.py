from pathlib import PurePath

from omi_skills.database.domain.sqlparse import Column
from omi_skills.database.domain.table_rules import PARSERS
from omi_skills.database.ports import MigrationSource


def schema(cfg, app, files: MigrationSource) -> dict[str, list[Column]]:
    """Tables in file order, keyed by unquoted name without schema.

    shortcut: DROP and RENAME are not read; add them when a legacy project's diagram shows stale tables.
    """
    tables: dict[str, list[Column]] = {}
    later_fk = []
    for rel in files.migration_files(cfg.root, app):
        parsed, fks = PARSERS[PurePath(rel).suffix](files.read(cfg.root, rel))
        later_fk.extend(fks)
        for table in parsed:
            if table.created:
                tables[table.name] = list(table.columns)
            else:
                tables.setdefault(table.name, []).extend(table.columns)
    for table, column, ref in later_fk:
        for item in tables.get(table, []):
            if item.name == column:
                item.has_fk, item.ref = True, item.ref or ref
    return tables
