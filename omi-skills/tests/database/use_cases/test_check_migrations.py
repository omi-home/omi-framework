import helpers  # noqa: F401

from omi_skills.database.use_cases.check_migrations import check_migrations
from omi_skills.shared.domain.config import App, Config


class FakeMigrationSource:
    def __init__(self, texts, hashes, docs=None):
        self.texts = texts
        self._hashes = hashes
        self.docs = docs or {}

    def migration_files(self, root, app):
        return sorted(self.texts)

    def read(self, root, rel):
        return self.texts[rel]

    def hashes(self, root, rels):
        return {rel: self._hashes[rel] for rel in rels}

    def doc_files(self, root, app):
        return sorted(self.docs)


class FakeStateStore:
    def __init__(self, value=None):
        self.value = value or {}
        self.saved = []

    def load_state(self, root):
        return self.value

    def save_state(self, root, state):
        self.saved.append(state)


def config():
    return Config(root="/project", apps=[App("api", "go", "postgres", "migrations")])


def test_no_state_write_when_update_state_false():
    files = FakeMigrationSource({"m1.sql": "CREATE TABLE OrderItems (id int);"}, {"m1.sql": "new"})
    state = FakeStateStore({"apps": {"api": {"migrations": {"m1.sql": "old"}, "docs": {}}}})
    check_migrations(config(), files, state, update_state=False)
    assert state.saved == []


def test_foreign_key_in_later_file_counts():
    files = FakeMigrationSource({
        "m1.sql": "CREATE TABLE orders (id bigserial PRIMARY KEY, customer_id bigint, created_at timestamptz, updated_at timestamptz);",
        "m2.sql": "ALTER TABLE orders ADD CONSTRAINT fk FOREIGN KEY (customer_id) REFERENCES customers(id);",
    }, {"m1.sql": "one", "m2.sql": "two"})
    state = FakeStateStore()
    assert [v.rule for v in check_migrations(config(), files, state)] == []
