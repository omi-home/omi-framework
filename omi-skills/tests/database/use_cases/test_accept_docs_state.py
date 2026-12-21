import helpers  # noqa: F401

from fake_migration_files import FakeMigrationFiles, FakeStateStore
from omi_skills.database.use_cases.accept_docs_state import accept_docs_state
from omi_skills.shared.domain.config import App, Config


def test_records_current_hashes():
    files = FakeMigrationFiles(
        migrations=["api/migrations/m1.sql"],
        docs=["api/docs/database/db.md"],
        hashes={
            "api/migrations/m1.sql": "migration-hash",
            "api/docs/database/db.md": "doc-hash",
        },
    )
    state = FakeStateStore()
    cfg = Config(root="/project", apps=[App("api", "go", "postgres", "migrations")])
    accept_docs_state(cfg, files, state)
    assert state.value == {"apps": {"api": {
        "migrations": {"api/migrations/m1.sql": "migration-hash"},
        "docs": {"api/docs/database/db.md": "doc-hash"},
    }}}
