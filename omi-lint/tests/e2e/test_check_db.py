"""omi-check rules 3-4: database names, foreign keys, required columns, docs updated with migrations."""
import tempfile
import unittest
from pathlib import Path

from helpers import make_project, run_main

PG = {"apps": [{"path": "api", "stack": "go", "database": "postgres"}]}
CLEAN = """CREATE TABLE orders (
  id bigserial PRIMARY KEY,
  customer_id bigint NOT NULL REFERENCES customers(id),
  created_at timestamptz NOT NULL,
  updated_at timestamptz NOT NULL
);
"""


def db(root, update_state=True):
    from omi_lint.entry import check_cli as cli
    res = cli.run_check(Path(root), update_state=update_state)
    return sorted((v.rule, v.problem) for v in res.all if v.rule.startswith("db-"))


class DbRules(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def project(self, cfg, sql, path="api/migrations/0001_init.sql"):
        return make_project(self.tmp, cfg, {path: sql, "api/docs/database/orders.md": "# orders\n"})

    def test_postgres_names(self):
        # Catches: PascalCase or abbreviated names slipping into a snake_case database.
        sql = ("CREATE TABLE OrderItems (Id serial PRIMARY KEY, ord_amt int, "
               "created_at timestamptz, updated_at timestamptz);\n" + CLEAN.replace("orders", "order_items"))
        got = [p for r, p in db(self.project(PG, sql)) if r == "db-name"]
        self.assertEqual(len(got), 3, got)
        for name in ("OrderItems", "Id", "ord_amt"):
            self.assertTrue(any(name in p for p in got), name)

    def test_mssql_names(self):
        # Catches: postgres casing applied to MSSQL (or MSSQL tables left unchecked).
        cfg = {"apps": [{"path": "api", "stack": "go", "database": "mssql"}]}
        sql = "CREATE TABLE [order_items] ([Id] INT PRIMARY KEY, [CreatedAt] DATETIME2, [UpdatedAt] DATETIME2)\nGO\n"
        got = db(self.project(cfg, sql))
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0][0], "db-name")
        self.assertIn("order_items", got[0][1])

    def test_fk_required(self):
        # Catches: reference columns without a real foreign key (relations unclear).
        base = "CREATE TABLE orders (id bigserial PRIMARY KEY, customer_id bigint{fk}, created_at timestamptz, updated_at timestamptz{extra});"
        cases = {
            "": ["db-fk"],
            " REFERENCES customers(id)": [],
        }
        for fk, want in cases.items():
            with self.subTest(fk=fk), tempfile.TemporaryDirectory() as t:
                root = make_project(t, PG, {"api/migrations/1.sql": base.format(fk=fk, extra="")})
                self.assertEqual([r for r, _ in db(root)], want)
        with tempfile.TemporaryDirectory() as t:
            sql = base.format(fk="", extra=", CONSTRAINT fk_c FOREIGN KEY (customer_id) REFERENCES customers(id)")
            root = make_project(t, PG, {"api/migrations/1.sql": sql})
            self.assertEqual(db(root), [])
        with tempfile.TemporaryDirectory() as t:
            root = make_project(t, PG, {"api/migrations/2.sql": "ALTER TABLE orders ADD COLUMN customer_id int;"})
            got = db(root)
            self.assertEqual([r for r, _ in got], ["db-fk"])
            self.assertIn("orders.customer_id", got[0][1])
        with tempfile.TemporaryDirectory() as t:
            # Catches: a foreign key added by a later migration file still reported as missing.
            root = make_project(t, PG, {
                "api/migrations/1.sql": base.format(fk="", extra=""),
                "api/migrations/2.sql": "ALTER TABLE orders ADD CONSTRAINT fk_c FOREIGN KEY (customer_id) REFERENCES customers(id);",
            })
            self.assertEqual(db(root), [])

    def test_not_fk_declaration(self):
        # Catches: polymorphic/trace ids reported as missing foreign keys, or the declaration skipping real ones.
        audit = ("CREATE TABLE audit (id bigserial PRIMARY KEY, target_id bigint, trace_id bigint, "
                 "customer_id bigint, created_at timestamptz, updated_at timestamptz);\n")
        decl = ("COMMENT ON COLUMN public.audit.target_id IS 'not a foreign key: any table';\n"
                "COMMENT ON COLUMN \"audit\".\"trace_id\" IS 'NOT A FOREIGN KEY: request trace';\n")
        cases = {
            "same file": ({"api/migrations/1.sql": audit + decl}, 1),
            "later file": ({"api/migrations/1.sql": audit, "api/migrations/2.sql": decl}, 1),
            "empty reason": ({"api/migrations/1.sql": audit + "COMMENT ON COLUMN audit.customer_id IS 'not a foreign key:';\n" + decl}, 1),
            "in a sql comment": ({"api/migrations/1.sql": audit + "-- " + decl.replace("\n", "\n-- ")}, 3),
        }
        for name, (files, want) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as t:
                got = [p for r, p in db(make_project(t, PG, files)) if r == "db-fk"]
                self.assertEqual(len(got), want, got)
                if want == 1:
                    self.assertIn("audit.customer_id", got[0])

    def test_table_requires_pk_and_timestamps(self):
        # Catches: tables without a primary key or audit timestamps.
        no_pk = "CREATE TABLE notes (body text, created_at timestamptz, updated_at timestamptz);"
        no_upd = "CREATE TABLE notes (id serial PRIMARY KEY, created_at timestamptz);"
        join = ("CREATE TABLE product_categories (product_id int REFERENCES products(id), "
                "category_id int REFERENCES categories(id), created_at timestamptz, updated_at timestamptz, "
                "PRIMARY KEY (product_id, category_id));")
        for sql, want in ((no_pk, ["db-table"]), (no_upd, ["db-table"]), (join, [])):
            with self.subTest(sql=sql[:30]), tempfile.TemporaryDirectory() as t:
                root = make_project(t, PG, {"api/migrations/1.sql": sql})
                self.assertEqual([r for r, _ in db(root)], want)

    def test_alembic_and_ef(self):
        # Catches: ORM migrations (Alembic, EF Core) escaping the database rules.
        alembic = '''def upgrade():
    op.create_table(
        "Orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime()),
        sa.Column("updated_at", sa.DateTime()),
    )
'''
        ef = '''migrationBuilder.CreateTable(
    name: "order_items",
    columns: table => new
    {
        Id = table.Column<int>(type: "int", nullable: false),
        CreatedAt = table.Column<DateTime>(nullable: false),
        UpdatedAt = table.Column<DateTime>(nullable: false)
    },
    constraints: table =>
    {
        table.PrimaryKey("PK_order_items", x => x.Id);
    });
'''
        root = make_project(self.tmp, {"apps": [
            {"path": "svc", "stack": "python", "database": "postgres"},
            {"path": "be", "stack": "dotnet", "database": "mssql"},
        ]}, {
            "svc/alembic/versions/0001_init.py": alembic,
            "be/src/Shop/Migrations/20240101_Init.cs": ef,
            "be/src/Shop/Migrations/20240101_Init.Designer.cs": ef,
        })
        from omi_lint.entry import check_cli as cli
        got = sorted((v.rule, v.path) for v in cli.run_check(root).all if v.rule.startswith("db-"))
        self.assertEqual(got, [
            ("db-fk", "svc/alembic/versions/0001_init.py"),
            ("db-name", "be/src/Shop/Migrations/20240101_Init.cs"),
            ("db-name", "svc/alembic/versions/0001_init.py"),
        ])

    def test_docs_rule(self):
        # Catches: schema changes merged without the ER diagram/doc being updated.
        root = self.project(PG, CLEAN)
        mig, doc = root / "api/migrations/0001_init.sql", root / "api/docs/database/orders.md"
        self.assertEqual(db(root), [])  # first run snapshots
        mig.write_text(CLEAN + "-- add index\n", encoding="utf-8")
        got = db(root)
        self.assertEqual([r for r, _ in got], ["db-docs"])
        doc.write_text("# orders\n```mermaid\nerDiagram\n    orders\n```\n", encoding="utf-8")
        self.assertEqual(db(root), [])
        self.assertEqual(db(root), [])
        # Catches: an unrelated docs edit (a typo fix) letting a later migration through.
        doc.write_text("# orders\ntypo fixed\n", encoding="utf-8")
        self.assertEqual(db(root), [])
        mig.write_text(CLEAN + "-- later\n", encoding="utf-8")
        self.assertEqual([r for r, _ in db(root)], ["db-docs"])
        doc.write_text("# orders\n```mermaid\nerDiagram\n    orders\n```\nupdated for later\n", encoding="utf-8")
        self.assertEqual(db(root), [])

    def test_accepted_docs_gap_does_not_hide_later_edits(self):
        # Catches: a baselined db-docs key hiding every later change to the same migration.
        from omi_lint.shared.adapters import state_store as store
        root = self.project(PG, CLEAN)
        mig = root / "api/migrations/0001_init.sql"
        db(root)
        mig.write_text(CLEAN + "-- index only\n", encoding="utf-8")
        self.assertEqual([r for r, _ in db(root)], ["db-docs"])
        code, _ = run_main(["--root", str(root), "--write-baseline"])
        self.assertEqual(code, 0)
        self.assertEqual(store.load_baseline(root), set())
        self.assertEqual(db(root), [])
        mig.write_text(CLEAN + "-- index only\n-- now a new column\n", encoding="utf-8")
        self.assertEqual([r for r, _ in db(root)], ["db-docs"])


if __name__ == "__main__":
    unittest.main()
