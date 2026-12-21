from omi_skills.database.ports import MigrationSource, StateStore


def accept_docs_state(cfg, files: MigrationSource, state: StateStore) -> None:
    """--write-baseline: take today's migrations and docs as in step. db-docs is not
    baselined by key, or a later edit to the same migration would stay hidden."""
    current_state = state.load_state(cfg.root)
    for app in cfg.apps:
        if not app.database or not app.migrations:
            continue
        migration_rels = files.migration_files(cfg.root, app)
        doc_rels = files.doc_files(cfg.root, app)
        current_state.setdefault("apps", {})[app.path] = {
            "migrations": files.hashes(cfg.root, migration_rels),
            "docs": files.hashes(cfg.root, doc_rels),
        }
    state.save_state(cfg.root, current_state)
