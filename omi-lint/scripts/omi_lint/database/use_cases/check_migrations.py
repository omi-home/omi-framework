import re
from pathlib import PurePath

from omi_lint.database.domain.docs_state import diagram_tables, docs_rule
from omi_lint.database.domain.sqlparse import declared_not_fk
from omi_lint.database.domain.table_rules import PARSERS, check_table
from omi_lint.database.ports import MigrationSource, StateStore
from omi_lint.shared.domain.violation import Violation


_DOWNGRADE = re.compile(r"^(?:async\s+)?def downgrade\b.*?(?=^(?:async\s+)?def\b|\Z)", re.M | re.S)
_DOWN = re.compile(r"void\s+Down\s*\(")


def _forward(rel: str, text: str) -> str:
    """The text of a migration without its rollback: what the migration creates, not what undoing it re-creates."""
    if rel.endswith(".down.sql"):
        return ""
    if rel.endswith(".py"):
        head = _DOWNGRADE.search(text)
        return text[:head.start()] + text[head.end():] if head else text
    if rel.endswith(".cs") and (down := _DOWN.search(text)):
        depth, end = 0, down.end()
        for end, char in enumerate(text[down.end():], down.end()):
            depth += (char == "{") - (char == "}")
            if char == "}" and depth == 0:
                break
        return text[:down.start()] + text[end + 1:]
    return text


def check_migrations(cfg, files: MigrationSource, state: StateStore, update_state: bool = True) -> list[Violation]:
    out: list[Violation] = []
    current_state = state.load_state(cfg.root)
    dirty = False
    for app in cfg.apps:
        if not app.database or not app.migrations:
            continue
        migration_rels = files.migration_files(cfg.root, app)
        created: dict[str, set[str]] = {}
        parsed: list[tuple[str, list]] = []
        later_fk: set[tuple[str, str]] = set()
        not_fk: set[tuple[str, str]] = set()
        for rel in migration_rels:
            text = files.read(cfg.root, rel)
            tables, foreign_keys = PARSERS[PurePath(rel).suffix](text)
            if rel.endswith(".sql"):
                not_fk |= declared_not_fk(text)
            parsed.append((rel, tables))
            forward = _forward(rel, text)
            created[rel] = {table.name for table in (PARSERS[PurePath(rel).suffix](forward)[0] if forward else [])
                            if table.created}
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
        diagram: set[str] = set()
        for doc in doc_rels:
            diagram |= diagram_tables(files.read(cfg.root, doc))
        violations, changed = docs_rule(app, migration_hashes, doc_hashes, current_state, created, diagram)
        out.extend(violations)
        dirty = dirty or changed
    if dirty and update_state:
        state.save_state(cfg.root, current_state)
    return out
