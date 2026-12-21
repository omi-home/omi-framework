import helpers  # noqa: F401

from omi_skills.database.domain.object_rules import object_violations, order_entry
from omi_skills.shared.domain.config import App


def test_order_entry_puts_types_before_tables():
    texts = {
        "public/tables/orders.sql": "CREATE TABLE orders (id bigint);",
        "public/types/status.sql": "CREATE TYPE status AS ENUM ('new');",
    }
    assert order_entry(texts) == ["\\i public/types/status.sql", "\\i public/tables/orders.sql"]


def test_object_name_outside_layout():
    app = App("database/shop", "database", "postgres", "*/tables")
    violations = object_violations(app, "public/tables/wrong.sql", "CREATE TABLE right (id bigint);")
    assert [(v.rule, v.problem) for v in violations] == [("naming", "file name ≠ object name right")]
