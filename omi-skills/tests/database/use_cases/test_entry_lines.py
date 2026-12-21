"""entry_lines: Postgres schema.sql load order from object files."""
import tempfile
import unittest

from helpers import SCRIPTS, make_project

PG = "database/shop_db/"
CFG = {"apps": [{"path": "database/shop_db", "stack": "database", "database": "postgres"}]}
TS = "created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL"
FILES = {
    PG + "public/tables/customers.sql": f"CREATE TABLE customers (id bigint PRIMARY KEY, {TS});",
    PG + "public/tables/orders.sql": (f"CREATE TABLE orders (id bigint PRIMARY KEY, "
                                      f"customer_id bigint NOT NULL REFERENCES customers(id), {TS});"),
    PG + "public/tables/addresses.sql": (f"CREATE TABLE addresses (id bigint PRIMARY KEY, "
                                         f"customer_id bigint NOT NULL REFERENCES public.customers(id), {TS});"),
    PG + "docs/shared.md": "x",
}


class Entry(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_project(self._tmp.name, CFG, FILES)

    def tearDown(self):
        self._tmp.cleanup()

    def lines(self):
        from omi_skills.database.use_cases.entry_lines import entry_lines
        from omi_skills.shared.adapters.file_source import FileSource
        from omi_skills.shared.adapters.settings_file import load_config

        cfg = load_config(self.root)
        return entry_lines(cfg, cfg.apps[0], FileSource())

    def test_entry_orders_by_foreign_key(self):
        # Catches: pgschema failing because orders loads before the table it references.
        self.assertEqual(self.lines(), ["\\i public/tables/customers.sql",
                                        "\\i public/tables/addresses.sql",
                                        "\\i public/tables/orders.sql"])

    def test_entry_kinds_and_cycle(self):
        extra = {
            PG + "public/types/order_status.sql": "CREATE TYPE order_status AS ENUM ('new');",
            PG + "public/views/open_orders.sql": "CREATE VIEW open_orders AS SELECT 1;",
            PG + "security/roles.sql": "CREATE ROLE app;",
            PG + "scripts/seed.sql": "INSERT INTO customers VALUES (1);",
            PG + "public/tables/a_items.sql": f"CREATE TABLE a_items (id bigint PRIMARY KEY, b_item_id bigint REFERENCES b_items(id), {TS});",
            PG + "public/tables/b_items.sql": f"CREATE TABLE b_items (id bigint PRIMARY KEY, a_item_id bigint REFERENCES a_items(id), {TS});",
        }
        make_project(self._tmp.name, None, extra)
        lines = self.lines()
        self.assertEqual(lines[0], "\\i public/types/order_status.sql")
        self.assertEqual(lines[-2:], ["\\i public/views/open_orders.sql", "\\i security/roles.sql"])
        self.assertIn("-- cycle: a_items, b_items", lines)
        self.assertLess(lines.index("\\i public/tables/orders.sql"), lines.index("-- cycle: a_items, b_items"))
        self.assertNotIn("\\i scripts/seed.sql", lines)

    def test_entry_functions_around_tables(self):
        # Catches (seen with pgschema 1.15): a table's trigger loaded before its function
        # ("function set_updated_at() does not exist"), and a function returning a table's
        # row type loaded before that table ('type "orders" does not exist').
        extra = {
            PG + "public/functions/set_updated_at.sql":
                "CREATE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END; $$;",
            PG + "public/functions/unpaid_orders.sql":
                "CREATE FUNCTION unpaid_orders() RETURNS SETOF orders LANGUAGE sql AS $$ SELECT * FROM orders $$;",
            PG + "public/functions/customer_count.sql":
                "CREATE FUNCTION customer_count() RETURNS bigint LANGUAGE sql AS $$ SELECT count(*) FROM customers $$;",
            PG + "public/views/a_open_orders.sql": "CREATE VIEW a_open_orders AS SELECT * FROM b_all_orders;",
            PG + "public/views/b_all_orders.sql": "CREATE VIEW b_all_orders AS SELECT * FROM orders;",
        }
        make_project(self._tmp.name, None, extra)
        lines = self.lines()
        first_table = lines.index("\\i public/tables/customers.sql")
        self.assertLess(lines.index("\\i public/functions/set_updated_at.sql"), first_table)
        self.assertLess(lines.index("\\i public/functions/customer_count.sql"), first_table)
        self.assertGreater(lines.index("\\i public/functions/unpaid_orders.sql"),
                           lines.index("\\i public/tables/orders.sql"))
        self.assertLess(lines.index("\\i public/views/b_all_orders.sql"),
                        lines.index("\\i public/views/a_open_orders.sql"))


if __name__ == "__main__":
    unittest.main()
