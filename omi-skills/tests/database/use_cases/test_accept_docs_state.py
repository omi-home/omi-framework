import helpers  # noqa: F401

from omi_skills.database.use_cases.accept_docs_state import accept_docs_state
from omi_skills.shared.domain.config import App, Config


class FakeMigrationSource:
    def migration_files(self, root, app):
        return ["api/migrations/m1.sql"]

    def read(self, root, rel):
        return "sql"

    def hashes(self, root, rels):
        return {rel: "migration-hash" for rel in rels}

    def doc_files(self, root, app):
        return ["api/docs/database/db.md"]


class FakeStateStore:
    def __init__(self):
        self.value = {}

    def load_state(self, root):
        return self.value

    def save_state(self, root, state):
        self.value = state


def test_records_current_hashes():
    files, state = FakeMigrationSource(), FakeStateStore()
    cfg = Config(root="/project", apps=[App("api", "go", "postgres", "migrations")])
    accept_docs_state(cfg, files, state)
    assert state.value == {"apps": {"api": {
        "migrations": {"api/migrations/m1.sql": "migration-hash"},
        "docs": {"api/docs/database/db.md": "migration-hash"},
    }}}
