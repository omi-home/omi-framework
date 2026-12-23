import helpers  # noqa: F401

from omi_skills.database.domain.sqlparse import Column, Table
from omi_skills.database.domain.table_rules import check_table


def test_postgres_name_not_snake_case():
    violations = check_table(Table("OrderItem", 1, [
        Column("id", 1, False), Column("created_at", 1, False), Column("updated_at", 1, False),
    ], has_pk=True), "postgres", "m.sql")
    assert [(v.rule, v.fix) for v in violations] == [("db-name", "rename to order_item")]


def test_reference_without_foreign_key():
    table = Table("orders", 1, [
        Column("customer_id", 2, False), Column("created_at", 1, False), Column("updated_at", 1, False),
    ], has_pk=True)
    violations = check_table(table, "postgres", "m.sql")
    assert [(v.rule, v.fix) for v in violations] == [("db-fk", "add REFERENCES <table>(id) / a FOREIGN KEY constraint, "
                                                              'or say "not a foreign key: <reason>" in the column\'s comment')]


def test_not_fk_column_is_skipped():
    table = Table("orders", 1, [
        Column("trace_id", 2, False, not_fk=True), Column("created_at", 1, False), Column("updated_at", 1, False),
    ], has_pk=True)
    assert check_table(table, "postgres", "m.sql") == []
