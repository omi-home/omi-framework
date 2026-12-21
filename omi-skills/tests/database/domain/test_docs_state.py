import helpers  # noqa: F401

from omi_skills.database.domain.docs_state import docs_rule
from omi_skills.shared.domain.config import App


def test_migration_change_without_docs_change():
    app = App("api", "go", "postgres", "migrations")
    state = {"apps": {"api": {"migrations": {"m1.sql": "old"}, "docs": {"api/docs/database/x.md": "same"}}}}
    violations, changed = docs_rule(app, {"m1.sql": "new"}, {"api/docs/database/x.md": "same"}, state)
    assert len(violations) == 1
    assert violations[0].rule == "db-docs"
    assert changed is False


def test_first_run_records_state():
    app = App("api", "go", "postgres", "migrations")
    state = {}
    assert docs_rule(app, {"m1.sql": "hash"}, {"api/docs/database/x.md": "hash"}, state) == ([], True)
    assert state["apps"]["api"] == {"migrations": {"m1.sql": "hash"}, "docs": {"api/docs/database/x.md": "hash"}}
