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


def rollback_case(rel, text):
    files = FakeMigrationFiles(migrations=[rel], texts={rel: text, "d.md": "```mermaid\nerDiagram\n    customers\n```\n"},
                               docs=["d.md"], hashes={rel: "new", "d.md": "b"})
    state = FakeStateStore({"apps": {"api": {"migrations": {rel: "old"}, "docs": {"d.md": "a"}}}})
    return [v.problem for v in check_migrations(config(), files, state) if v.rule == "db-docs"]


T = "id bigserial PRIMARY KEY, created_at timestamptz, updated_at timestamptz"


def test_rollback_that_recreates_a_dropped_table_is_accepted():
    # Catches: the table a rollback re-creates demanded in the docs diagram.
    cases = {
        "0001.down.sql": f"CREATE TABLE orders ({T});",
        "0001.py": f"def upgrade():\n    op.drop_table('orders')\n\n\ndef downgrade():\n    op.create_table('orders', sa.Column('id', sa.BigInteger))\n",
        "0002.py": "def upgrade():\n    op.drop_table('orders')\n\n\ndef downgrade():\n    note = \"\"\"\nop.create_table('orders', sa.Column('id', sa.BigInteger))\n\"\"\"\n",
        "0001.cs": "class M { void Up(MigrationBuilder b) { b.DropTable(name: \"Orders\"); }\n"
                   "void Down(MigrationBuilder b) { b.CreateTable(name: \"Orders\", columns: t => new { Id = t.Column<long>() }, constraints: t => { }); } }",
    }
    for rel, text in cases.items():
        assert rollback_case(rel, text) == [], rel


def test_rollback_written_first_does_not_hide_the_forward_tables():
    # Catches: everything after `def downgrade` cut, forward tables included.
    text = (f"def downgrade():\n    op.drop_table('orders')\n\n\ndef upgrade():\n"
            "    op.create_table('orders', sa.Column('id', sa.BigInteger))\n")
    assert rollback_case("0001.py", text) == ["table 'orders' is in no erDiagram of the docs"]
    cs = ("class M { void Down(MigrationBuilder b) { b.DropTable(name: \"Orders\"); }\n"
          "void Up(MigrationBuilder b) { b.CreateTable(name: \"Orders\", columns: t => new { Id = t.Column<long>() }, constraints: t => { }); } }")
    assert rollback_case("0001.cs", cs) == ["table 'Orders' is in no erDiagram of the docs"]
