from pathlib import PurePath

from omi_skills.database.domain.docs_state import docs_rule
from omi_skills.database.domain.sqlparse import declared_not_fk
from omi_skills.database.domain.table_rules import PARSERS, check_table
from omi_skills.database.ports import MigrationSource, StateStore
from omi_skills.shared.domain.violation import Violation


def check_migrations(cfg, files: MigrationSource, state: StateStore, update_state: bool = True) -> list[Violation]:
    out: list[Violation] = []
    current_state = state.load_state(cfg.root)
    dirty = False
    for app in cfg.apps:
        if not app.database or not app.migrations:
            continue
        migration_rels = files.migration_files(cfg.root, app)
        parsed: list[tuple[str, list]] = []
        later_fk: set[tuple[str, str]] = set()
        not_fk: set[tuple[str, str]] = set()
        for rel in migration_rels:
            text = files.read(cfg.root, rel)
            tables, foreign_keys = PARSERS[PurePath(rel).suffix](text)
            if rel.endswith(".sql"):
                not_fk |= declared_not_fk(text)
            parsed.append((rel, tables))
            later_fk |= {(table, column) for table, column, _ in foreign_keys}
        for rel, tables in parsed:  # a foreign key may be added in a later migration file
            for table in tables:
                for column in table.columns:
                    column.has_fk = column.has_fk or (table.name, column.name) in later_fk
                    column.not_fk = column.not_fk or (table.name, column.name) in not_fk
                out.extend(check_table(table, app.database, rel))
        migration_hashes = files.hashes(cfg.root, migration_rels)
        doc_rels = files.doc_files(cfg.root, app)
        doc_hashes = files.hashes(cfg.root, doc_rels)
        violations, changed = docs_rule(app, migration_hashes, doc_hashes, current_state)
        out.extend(violations)
        dirty = dirty or changed
    if dirty and update_state:
        state.save_state(cfg.root, current_state)
    return out
