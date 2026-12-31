import helpers  # noqa: F401

from omi_lint.database.domain.docs_state import diagram_tables, docs_rule
from omi_lint.shared.domain.config import App


def test_migration_change_without_docs_change():
    app = App("api", "go", "postgres", "migrations")
    state = {"apps": {"api": {"migrations": {"m1.sql": "old"}, "docs": {"api/docs/database/x.md": "same"}}}}
    violations, changed = docs_rule(app, {"m1.sql": "new"}, {"api/docs/database/x.md": "same"}, state)
    assert len(violations) == 1
    assert violations[0].rule == "db-docs"
    assert changed is False


def test_first_run_records_state():
    app = App("api", "go", "postgres", "migrations")
    state = {}
    assert docs_rule(app, {"m1.sql": "hash"}, {"api/docs/database/x.md": "hash"}, state) == ([], True)
    assert state["apps"]["api"] == {"migrations": {"m1.sql": "hash"}, "docs": {"api/docs/database/x.md": "hash"}}


DOC = """Tables
```mermaid
erDiagram
    orders {
        bigint customer_id
    }
    customers ||--o{ invoices : has
    shipments[Shipment list]
    refunds:::money {
        bigint id
    }
    carts||--o{cart_items:holds
    users one to many sessions : opens
    badges only one to zero or more perks : gives
    stores zero or one optionally to many stalls : has
    customers||--o{orders : has
    customers||--||offers : has
    clients ||--o{ deals : has
    clients ||--|| quotes : has
    not a relation at all
```
Also see payments here.
"""


def test_diagram_tables_entity_both_relationship_ends_not_outside_text():
    assert diagram_tables(DOC) == {"orders", "customers", "invoices", "shipments", "refunds", "carts", "cart_items",
                                   "users", "sessions", "badges", "perks", "stores", "stalls", "orders", "offers", "clients", "deals", "quotes"}


def test_mermaid_number_aliases_on_both_relationship_ends():
    # Catches: Mermaid's numeric cardinality aliases not being read as relationship ends.
    for line in (
        "orders 1 to zero or more items : has",
        "orders 1 to 0+ items : has",
        "orders 1+ to many(0) items : has",
        "orders only one optionally to many(1) items : has",
    ):
        assert diagram_tables(f"```mermaid\nerDiagram\n    {line}\n```\n") == {"orders", "items"}, line


def app():
    return App("api", "go", "postgres", "migrations")


def saved():
    return {"apps": {"api": {"migrations": {"m1.sql": "old"}, "docs": {"d.md": "a"}}}}


def test_new_table_missing_from_diagram_is_named_and_state_kept():
    violations, changed = docs_rule(app(), {"m1.sql": "new"}, {"d.md": "b"}, saved(),
                                    {"m1.sql": {"payments"}}, {"orders"})
    assert [(v.rule, v.path, v.problem) for v in violations] == [
        ("db-docs", "m1.sql", "table 'payments' is in no erDiagram of the docs")]
    assert changed is False


def test_new_table_in_the_diagram_passes():
    assert docs_rule(app(), {"m1.sql": "new"}, {"d.md": "b"}, saved(),
                     {"m1.sql": {"Payments"}}, {"payments"}) == ([], True)


def test_old_missing_table_is_not_judged_by_an_unrelated_migration():
    state = saved()
    state["apps"]["api"]["migrations"]["m2.sql"] = "same"
    violations, _ = docs_rule(app(), {"m1.sql": "old", "m2.sql": "same", "m3.sql": "new"}, {"d.md": "b"}, state,
                              {"m1.sql": {"payments"}, "m3.sql": set()}, set())
    assert violations == []


def test_schema_qualified_diagram_name_stands_for_its_table():
    # Catches: `sales.orders` in the diagram not standing for the `orders` a migration creates.
    assert docs_rule(app(), {"m1.sql": "new"}, {"d.md": "b"}, saved(),
                     {"m1.sql": {"orders"}}, {"sales.orders"}) == ([], True)


def test_plain_diagram_name_still_stands_for_its_table():
    assert docs_rule(app(), {"m1.sql": "new"}, {"d.md": "b"}, saved(),
                     {"m1.sql": {"orders"}}, {"orders"}) == ([], True)
