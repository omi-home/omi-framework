import unittest

import helpers  # noqa: F401
from fake_migration_files import FakeMigrationFiles

from omi_skills.database.domain.sqlparse import Column
from omi_skills.database.use_cases.schema import schema
from omi_skills.shared.domain.config import App, Config


def config():
    return Config(root="/project", apps=[App("api", "go", "postgres", "migrations")])


class Schema(unittest.TestCase):
    def test_schema_columns_and_later_fk(self):
        files = FakeMigrationFiles(
            migrations=["m1.sql", "m2.sql", "m3.sql"],
            texts={
                "m1.sql": "CREATE TABLE customers (id bigint PRIMARY KEY);",
                "m2.sql": "CREATE TABLE orders (id bigint PRIMARY KEY, customer_id bigint);",
                "m3.sql": "ALTER TABLE orders ADD CONSTRAINT fk_orders_customer "
                          "FOREIGN KEY (customer_id) REFERENCES customers(id);",
            },
        )
        tables = schema(config(), config().apps[0], files)
        self.assertEqual(sorted(tables), ["customers", "orders"])
        self.assertEqual([c.name for c in tables["orders"]], ["id", "customer_id"])
        customer_id = tables["orders"][-1]
        self.assertTrue(customer_id.has_fk)
        self.assertEqual(customer_id.ref, "customers")

    def test_schema_uses_injected_migration_source(self):
        files = FakeMigrationFiles(migrations=["m1.sql"], texts={"m1.sql": "CREATE TABLE notes (id int);"})
        tables = schema(config(), config().apps[0], files)
        self.assertEqual(list(tables), ["notes"])
        self.assertIsInstance(tables["notes"][0], Column)


if __name__ == "__main__":
    unittest.main()
