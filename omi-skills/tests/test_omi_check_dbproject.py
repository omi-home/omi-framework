"""omi-check on database projects (spec 6.9): layout, one object per file, table rules, docs, entry file."""
import tempfile
import unittest
from pathlib import Path

from helpers import make_project, run_main

MSSQL_CFG = {"apps": [{"path": "database/ShopDb", "stack": "database", "database": "mssql"}]}
PG_CFG = {"apps": [{"path": "database/shop_db", "stack": "database", "database": "postgres"}]}
CUSTOMERS = ("CREATE TABLE [dbo].[Customers] ([Id] BIGINT IDENTITY NOT NULL PRIMARY KEY, "
             "[FullName] NVARCHAR(200) NOT NULL, [CreatedAt] DATETIME2 NOT NULL, [UpdatedAt] DATETIME2 NOT NULL);")
PG_CUSTOMERS = ("CREATE TABLE customers (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, "
                "full_name text NOT NULL, created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL);")
DB = "database/ShopDb/"
PG = "database/shop_db/"


def check(root, update_state=True):
    from omi_check import cli
    res = cli.run_check(Path(root), update_state=update_state)
    return sorted((v.rule, v.path, v.problem, v.fix) for v in res.all)


class DbProject(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_dbproject_clean_layout_passes(self):
        root = make_project(self.tmp, MSSQL_CFG, {
            DB + "dbo/Tables/Customers.sql": CUSTOMERS,
            DB + "dbo/Views/ActiveCustomers.sql": "CREATE VIEW [dbo].[ActiveCustomers] AS SELECT [Id] FROM [dbo].[Customers];",
            DB + "Sales/StoredProcedures/GetCustomers.sql": "CREATE PROCEDURE [Sales].[GetCustomers] AS SELECT 1;",
            DB + "Scripts/PostDeployment.sql": "INSERT INTO x VALUES (1);",
            DB + "Security/Sales.sql": "CREATE SCHEMA [Sales];",
            DB + "docs/shared.md": "x"})
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 0, out)

    def test_dbproject_object_files(self):
        # Catches: a file that hides another object, or two objects in one file.
        root = make_project(self.tmp, MSSQL_CFG, {
            DB + "dbo/Tables/Client.sql": CUSTOMERS,
            DB + "dbo/Tables/Customers.sql": CUSTOMERS + "\nGO\nCREATE VIEW [dbo].[V] AS SELECT 1;",
            DB + "dbo/Customers.sql": CUSTOMERS,
            DB + "Sales/tables/Customers.sql": CUSTOMERS,  # wrong type-folder case (own schema: Windows is case-blind)
            DB + "docs/shared.md": "x"})
        got = [(r, p, prob) for r, p, prob, _ in check(root) if r in ("layout", "naming")]
        self.assertEqual(set(got), {
            ("layout", DB + "dbo/Customers.sql", "outside <schema>/<Type>/<Name>.sql"),
            ("naming", DB + "dbo/Tables/Client.sql", "file name ≠ object name Customers"),
            ("layout", DB + "dbo/Tables/Customers.sql", "one object per file"),
            ("layout", DB + "Sales/tables/Customers.sql", "outside <schema>/<Type>/<Name>.sql"),
        })
        self.assertEqual(len(got), 4, got)

    def test_dbproject_names(self):
        # Catches: a schema folder or object file in the wrong case for the engine.
        root = make_project(self.tmp, MSSQL_CFG, {
            DB + "sales/Tables/Orders.sql": CUSTOMERS.replace("[dbo].[Customers]", "[sales].[Orders]"),
            DB + "docs/shared.md": "x"})
        got = [(r, p) for r, p, _, _ in check(root) if r == "naming"]
        self.assertEqual(got, [("naming", DB + "sales")])

    def test_dbproject_table_rules(self):
        # Catches: the legacy table rules not running on a database project's table files.
        orders = ("CREATE TABLE [dbo].[Orders] ([Id] BIGINT NOT NULL PRIMARY KEY, [CustomerId] BIGINT NOT NULL, "
                  "[CreatedAt] DATETIME2 NOT NULL, [UpdatedAt] DATETIME2 NOT NULL);")
        root = make_project(self.tmp, MSSQL_CFG, {
            DB + "dbo/Tables/Orders.sql": orders,
            DB + "dbo/Tables/order_items.sql": CUSTOMERS.replace("[dbo].[Customers]", "[dbo].[order_items]"),
            DB + "docs/shared.md": "x"})
        rules = {(r, p) for r, p, _, _ in check(root)}
        self.assertIn(("db-fk", DB + "dbo/Tables/Orders.sql"), rules)
        self.assertIn(("db-name", DB + "dbo/Tables/order_items.sql"), rules)

    def test_dbproject_views_not_table_checked(self):
        # Catches: views or procedures fed to the table rules (no PK, no timestamps).
        root = make_project(self.tmp, MSSQL_CFG, {
            DB + "dbo/Views/CustomerIds.sql": "CREATE VIEW [dbo].[CustomerIds] AS SELECT [Id] AS [CustomerId] FROM [dbo].[Customers];",
            DB + "docs/shared.md": "x"})
        self.assertEqual(check(root), [])

    def test_dbproject_docs_rule(self):
        files = {DB + "dbo/Tables/Customers.sql": CUSTOMERS, DB + "docs/shared.md": "x"}
        root = make_project(self.tmp, MSSQL_CFG, files)
        self.assertEqual(check(root), [])  # first run records state
        (root / DB / "dbo/Tables/Customers.sql").write_text(CUSTOMERS.replace("NVARCHAR(200)", "NVARCHAR(300)"),
                                                            encoding="utf-8")
        got = [(r, p, f) for r, p, _, f in check(root)]
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0][:2], ("db-docs", DB + "dbo/Tables/Customers.sql"))
        self.assertIn("database/ShopDb/docs/", got[0][2])
        (root / DB / "docs/shared.md").write_text("y", encoding="utf-8")
        self.assertEqual(check(root), [])

    def test_postgres_project(self):
        root = make_project(self.tmp, PG_CFG, {
            PG + "public/tables/customers.sql": PG_CUSTOMERS,
            PG + "sales/Tables/x.sql": "CREATE TABLE x (id int);",
            PG + "schema.sql": "-- Generated by omi_db_entry.py; do not edit by hand.\n\\i public/tables/customers.sql\n",
            PG + "docs/shared.md": "x"})
        got = [(r, p) for r, p, _, _ in check(root)]
        self.assertEqual(got, [("layout", PG + "sales/Tables/x.sql")])

    def test_postgres_entry_rule(self):
        # Catches: pgschema planning a DROP for a table file left out of schema.sql.
        files = {PG + "public/tables/customers.sql": PG_CUSTOMERS, PG + "docs/shared.md": "x"}
        root = make_project(self.tmp, PG_CFG, files)
        got = [(r, p, f) for r, p, _, f in check(root)]
        self.assertEqual(got, [("db-entry", PG + "schema.sql", "run omi_db_entry.py")])
        (root / PG / "schema.sql").write_text("-- header\n\\i public/tables/customers.sql\n", encoding="utf-8")
        self.assertEqual(check(root), [])
        (root / PG / "public/tables/orders.sql").write_text(PG_CUSTOMERS.replace("customers", "orders"),
                                                           encoding="utf-8")
        self.assertIn("db-entry", [r for r, _, _, _ in check(root)])

    def test_database_stack_requires_database(self):
        from omi_check.config import ConfigError, load_config
        root = make_project(self.tmp, {"apps": [{"path": "db", "stack": "database"}]}, {"db/.keep": ""})
        with self.assertRaises(ConfigError) as ctx:
            load_config(root)
        self.assertIn("'database'", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
