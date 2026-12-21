from pathlib import Path

import helpers  # noqa: F401

from omi_skills.database.domain.risky import risky


def test_plan_check_flags_risky():
    assert [kind for _, kind in risky("ALTER TABLE orders DROP COLUMN total;")] == ["DROP COLUMN"]
    assert risky("ALTER TABLE orders ADD COLUMN note text;") == []
    assert [kind for _, kind in risky("DROP TABLE IF EXISTS old_orders;")] == ["DROP TABLE"]


def test_plan_check_column_types():
    assert [kind for _, kind in risky("ALTER TABLE orders ALTER COLUMN total TYPE integer;")] == ["ALTER COLUMN type"]
    assert [kind for _, kind in risky("ALTER TABLE orders ALTER COLUMN note SET DATA TYPE varchar(100);")] == [
        "ALTER COLUMN type"]
    assert risky("ALTER TABLE orders ALTER COLUMN note SET DEFAULT 'x';") == []


def test_plan_check_primary_key_and_lines():
    sql = ("-- DROP TABLE in a comment\n"
           "ALTER TABLE orders DROP CONSTRAINT orders_pkey;\n"
           "ALTER TABLE x DROP CONSTRAINT fk_x;")
    assert risky(sql) == [(2, "DROP PRIMARY KEY")]
