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


def migration_violations(migrations, texts, drawn):
    files = FakeMigrationFiles(
        migrations=list(migrations),
        texts={**texts, "d.md": "```mermaid\nerDiagram\n" + "".join(f"    {name}\n" for name in drawn) + "```\n"},
        docs=["d.md"],
    )
    state = FakeStateStore({"apps": {"api": {"migrations": {rel: "old" for rel in migrations}, "docs": {"d.md": "a"}}}})
    return [v for v in check_migrations(config(), files, state) if v.rule == "db-docs"]


def migration_case(migrations, texts, drawn):
    """db-docs problems of the given migration files, the docs' erDiagram naming `drawn`."""
    return [v.problem for v in migration_violations(migrations, texts, drawn)]


def test_sql_rollback_marker_ends_the_forward_text():
    # Catches: the table a rollback re-creates demanded of the docs.
    cases = {
        "0001.sql": f"-- +goose Up\nDROP TABLE orders;\n-- +goose Down\nCREATE TABLE orders ({T});\n",
        "0002.sql": f"-- migrate:up\nDROP TABLE orders;\n-- migrate:down\nCREATE TABLE orders ({T});\n",
        "0003.sql": f"-- +migrate Up\nDROP TABLE orders;\n    -- +MIGRATE Down\nCREATE TABLE orders ({T});\n",
    }
    for rel, text in cases.items():
        assert migration_case([rel], {rel: text}, ["customers"]) == [], rel


def test_sql_forward_create_is_not_undone_by_the_rollback_drop():
    # Catches: the rollback's DROP hiding a table the forward really creates.
    text = f"-- +goose Up\nCREATE TABLE orders ({T});\n-- +goose Down\nDROP TABLE orders;\n"
    assert migration_case(["0001.sql"], {"0001.sql": text}, ["customers"]) == [
        "table 'orders' is in no erDiagram of the docs"]


REBUILD = f"CREATE TABLE orders_new ({T});\nDROP TABLE orders;\nALTER TABLE orders_new RENAME TO orders;\n"


def test_a_renamed_table_is_demanded_under_its_new_name():
    assert migration_case(["0001.sql"], {"0001.sql": REBUILD}, ["orders"]) == []


def test_a_renamed_table_is_not_demanded_under_its_old_name():
    # Catches: the throw-away table of a rebuild demanded of the docs.
    assert migration_case(["0001.sql"], {"0001.sql": REBUILD}, ["customers"]) == [
        "table 'orders' is in no erDiagram of the docs"]


def test_a_table_a_later_file_drops_is_not_demanded():
    # Catches: a table gone before the release demanded of the docs.
    texts = {"0001.sql": f"CREATE TABLE draft ({T});\n", "0002.sql": "DROP TABLE draft;\n"}
    assert migration_case(["0001.sql", "0002.sql"], texts, ["customers"]) == []


def test_a_table_a_later_file_recreates_is_demanded_of_that_file():
    texts = {"0001.sql": "DROP TABLE IF EXISTS draft;\n", "0002.sql": f"CREATE TABLE draft ({T});\n"}
    assert migration_case(["0001.sql", "0002.sql"], texts, ["customers"]) == [
        "table 'draft' is in no erDiagram of the docs"]


def test_a_column_rename_is_not_a_table_rename():
    # Catches: `ALTER TABLE a RENAME COLUMN x TO y` read as `a` renamed to some other table.
    text = f"CREATE TABLE a ({T});\nALTER TABLE a RENAME COLUMN x TO y;\n"
    assert migration_case(["0001.sql"], {"0001.sql": text}, ["customers"]) == [
        "table 'a' is in no erDiagram of the docs"]


def test_a_drop_in_a_comment_is_not_a_statement():
    text = f"CREATE TABLE a ({T});\n-- DROP TABLE a\n"
    assert migration_case(["0001.sql"], {"0001.sql": text}, ["customers"]) == [
        "table 'a' is in no erDiagram of the docs"]


def test_a_table_renamed_in_a_later_file_is_demanded_of_that_file():
    # Catches: a rename across files demanded of neither file.
    texts = {"0001.sql": f"CREATE TABLE draft ({T});\n", "0002.sql": "ALTER TABLE draft RENAME TO orders;\n"}
    found = migration_violations(["0001.sql", "0002.sql"], texts, ["customers"])
    assert [(v.path, v.problem) for v in found] == [
        ("0002.sql", "table 'orders' is in no erDiagram of the docs")]


def test_a_table_renamed_in_a_later_file_passes_when_drawn():
    texts = {"0001.sql": f"CREATE TABLE draft ({T});\n", "0002.sql": "ALTER TABLE draft RENAME TO orders;\n"}
    assert migration_case(["0001.sql", "0002.sql"], texts, ["orders"]) == []


def test_a_rebuild_in_a_later_file_keeps_the_earlier_table_drawn():
    texts = {"0001.sql": f"CREATE TABLE orders ({T});\n",
             "0002.sql": f"CREATE TABLE orders_new ({T});\nDROP TABLE orders;\n"
                         "ALTER TABLE orders_new RENAME TO orders;\n"}
    assert migration_case(["0001.sql", "0002.sql"], texts, ["orders"]) == []
