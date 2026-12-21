import unittest

from omi_skills.database.domain.sqlparse import Column
from omi_skills.database.domain.er_diagram import er_diagram


class ErDiagram(unittest.TestCase):
    def test_entities_keys_and_relationship(self):
        tables = {
            "customers": [Column("id", 1, False, "bigserial")],
            "orders": [Column("id", 1, False, "bigint"), Column("customer_id", 2, True, "bigint", "customers")],
        }
        diagram = er_diagram(tables)
        self.assertIn("bigserial id PK", diagram)
        self.assertIn("bigint customer_id FK", diagram)
        self.assertIn('customers ||--o{ orders : "customer_id"', diagram)

    def test_only_keeps_relationships(self):
        tables = {
            "customers": [Column("id", 1, False, "bigserial")],
            "orders": [Column("id", 1, False, "bigint"), Column("customer_id", 2, True, "bigint", "customers")],
        }
        diagram = er_diagram(tables, {"orders"})
        self.assertNotIn("customers {", diagram)
        self.assertIn("orders {", diagram)
        self.assertIn("customers ||--o{ orders", diagram)


if __name__ == "__main__":
    unittest.main()
