import helpers  # noqa: F401

from fake_migration_files import FakeMigrationFiles, FakeStateStore
from omi_lint.database.use_cases.check_migrations import check_migrations
from omi_lint.shared.domain.config import App, Config


def config():
    return Config(root="/project", apps=[App("api", "go", "postgres", "migrations")])


def test_no_state_write_when_update_state_false():
    files = FakeMigrationFiles(
        migrations=["m1.sql"],
        texts={"m1.sql": "CREATE TABLE OrderItems (id int);"},
        hashes={"m1.sql": "new"},
    )
    state = FakeStateStore()
    check_migrations(config(), files, state, update_state=False)
    assert state.saved == []


def test_foreign_key_in_later_file_counts():
    files = FakeMigrationFiles(
        migrations=["m1.sql", "m2.sql"],
        texts={
            "m1.sql": "CREATE TABLE orders (id bigserial PRIMARY KEY, customer_id bigint, created_at timestamptz, updated_at timestamptz);",
            "m2.sql": "ALTER TABLE orders ADD CONSTRAINT fk FOREIGN KEY (customer_id) REFERENCES customers(id);",
        },
        hashes={"m1.sql": "one", "m2.sql": "two"},
    )
    state = FakeStateStore()
    assert [v.rule for v in check_migrations(config(), files, state)] == []


def test_new_table_missing_from_the_docs_diagram():
    files = FakeMigrationFiles(
        migrations=["m1.sql"],
        texts={"m1.sql": "CREATE TABLE orders (id bigserial PRIMARY KEY, created_at timestamptz, updated_at timestamptz);",
               "d.md": "```mermaid\nerDiagram\n    customers\n```\n"},
        docs=["d.md"], hashes={"m1.sql": "new", "d.md": "b"},
    )
    state = FakeStateStore({"apps": {"api": {"migrations": {"m1.sql": "old"}, "docs": {"d.md": "a"}}}})
    found = check_migrations(config(), files, state)
    assert [(v.rule, v.problem) for v in found] == [("db-docs", "table 'orders' is in no erDiagram of the docs")]
    assert state.saved == []
