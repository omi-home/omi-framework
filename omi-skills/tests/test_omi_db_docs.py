"""omi_db_docs.py: the erDiagram is drawn by a script, not by the model."""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from helpers import SCRIPTS, make_project

sys.path.insert(0, str(SCRIPTS))
import omi_db_docs  # noqa: E402

PG_CFG = {"apps": [{"path": "database/shop_db", "stack": "database", "database": "postgres"}]}
MS_CFG = {"apps": [{"path": "api", "stack": "go", "database": "mssql", "migrations": "migrations"}]}
PG_CUSTOMERS = "CREATE TABLE customers (id bigserial PRIMARY KEY, full_name varchar(200) NOT NULL);"
PG_ORDERS = ("CREATE TABLE orders (id bigserial PRIMARY KEY,\n"
             "  customer_id bigint NOT NULL REFERENCES customers(id), total numeric(12,2));")
MS_CUSTOMERS = "CREATE TABLE [dbo].[Customers] ([Id] BIGINT IDENTITY NOT NULL PRIMARY KEY, [FullName] NVARCHAR(200));"
MS_ORDERS = ("CREATE TABLE [dbo].[Orders] ([Id] BIGINT IDENTITY NOT NULL PRIMARY KEY, [CustomerId] BIGINT NOT NULL,\n"
             "  CONSTRAINT [FK_Orders_Customers] FOREIGN KEY ([CustomerId]) REFERENCES [dbo].[Customers] ([Id]));")


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = omi_db_docs.main(argv)
    return code, out.getvalue() + err.getvalue()


class DbDocs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def pg_project(self):
        return make_project(self.tmp, PG_CFG, {
            "database/shop_db/public/tables/customers.sql": PG_CUSTOMERS,
            "database/shop_db/public/tables/orders.sql": PG_ORDERS})

    def test_er_diagram_postgres_project(self):
        code, out = run(["--root", str(self.pg_project())])
        self.assertEqual(code, 0, out)
        self.assertTrue(out.startswith("```mermaid\nerDiagram\n"), out)
        self.assertIn("bigint customer_id FK", out)
        self.assertIn("bigserial id PK", out)
        self.assertIn("numeric total", out)
        self.assertIn('customers ||--o{ orders : "customer_id"', out)
        self.assertTrue(out.rstrip().endswith("```"), out)

    def test_er_diagram_mssql_migrations(self):
        # Catches: [dbo].[Customers] kept as the entity name, so the relationship points nowhere.
        root = make_project(self.tmp, MS_CFG, {
            "api/migrations/0001_customers.sql": MS_CUSTOMERS,
            "api/migrations/0002_orders.sql": MS_ORDERS})
        code, out = run(["--root", str(root)])
        self.assertEqual(code, 0, out)
        self.assertIn('Customers ||--o{ Orders : "CustomerId"', out)
        self.assertIn("bigint CustomerId FK", out)
        self.assertIn("nvarchar FullName", out)

    def test_legacy_migrations(self):
        cfg = {"apps": [{"path": "api", "stack": "go", "database": "postgres"}]}
        root = make_project(self.tmp, cfg, {
            "api/migrations/000001_init.up.sql": PG_CUSTOMERS + "\n" + PG_ORDERS,
            "api/migrations/000002_note.up.sql": "ALTER TABLE orders ADD COLUMN note text;"})
        code, out = run(["--root", str(root)])
        self.assertEqual(code, 0, out)
        self.assertIn("text note", out)
        self.assertIn('customers ||--o{ orders : "customer_id"', out)

    def test_later_foreign_key(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go", "database": "postgres"}]}, {
            "api/migrations/0001.sql": PG_CUSTOMERS + "\nCREATE TABLE orders (id bigserial PRIMARY KEY, customer_id bigint);",
            "api/migrations/0002.sql": "ALTER TABLE orders ADD CONSTRAINT fk FOREIGN KEY (customer_id) REFERENCES customers(id);"})
        _, out = run(["--root", str(root)])
        self.assertIn("bigint customer_id FK", out)
        self.assertIn('customers ||--o{ orders : "customer_id"', out)

    def test_tables_filter(self):
        code, out = run(["--root", str(self.pg_project()), "--tables", "orders"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("customers {", out)
        self.assertIn("orders {", out)
        self.assertIn("customers ||--o{ orders", out)

    def test_list(self):
        code, out = run(["--root", str(self.pg_project()), "--list"])
        self.assertEqual((code, out), (0, "customers\norders\n"))

    def test_two_database_apps_need_app(self):
        cfg = {"apps": PG_CFG["apps"] + [{"path": "database/other_db", "stack": "database", "database": "postgres"}]}
        root = make_project(self.tmp, cfg, {"database/shop_db/x": "", "database/other_db/x": ""})
        code, out = run(["--root", str(root)])
        self.assertEqual(code, 2)
        self.assertIn("--app", out)
        code, out = run(["--root", str(root), "--app", "database/other_db"])
        self.assertEqual(code, 0, out)

    def test_database_project_preferred_over_migrations(self):
        cfg = {"apps": [{"path": "api", "stack": "go", "database": "postgres"}] + PG_CFG["apps"]}
        root = make_project(self.tmp, cfg, {"api/migrations/0001.sql": "CREATE TABLE legacy (id int);",
                                            "database/shop_db/public/tables/customers.sql": PG_CUSTOMERS})
        _, out = run(["--root", str(root), "--list"])
        self.assertEqual(out, "customers\n")

    def test_no_database_app_exits_2(self):
        root = make_project(self.tmp, {"apps": [{"path": "web", "stack": "react"}]}, {"web/x": ""})
        code, out = run(["--root", str(root)])
        self.assertEqual(code, 2)
        self.assertEqual(len(out.strip().splitlines()), 1, out)


if __name__ == "__main__":
    unittest.main()
