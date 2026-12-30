"""sqlparse: column types and foreign-key targets, read for omi_db_docs and the Postgres entry order."""
import unittest

import helpers  # noqa: F401  (puts scripts/ on sys.path)
from omi_lint.database.domain.sqlparse import declared_not_fk, parse_alembic, parse_ef, parse_sql, tables_left

SQL = '''CREATE TABLE customers (id bigserial PRIMARY KEY, full_name varchar(200) NOT NULL);
CREATE TABLE orders (id bigserial PRIMARY KEY,
  customer_id bigint NOT NULL REFERENCES customers(id), total numeric(12,2));
ALTER TABLE orders ADD CONSTRAINT fk_x FOREIGN KEY (shop_id) REFERENCES public.shops(id);'''

MSSQL = '''CREATE TABLE [dbo].[Orders] (
    [Id] BIGINT IDENTITY NOT NULL PRIMARY KEY,
    [CustomerId] BIGINT NOT NULL,
    [Note] NVARCHAR(MAX) NULL,
    CONSTRAINT [FK_Orders_Customers] FOREIGN KEY ([CustomerId]) REFERENCES [dbo].[Customers] ([Id])
);'''

ALEMBIC = '''def upgrade():
    op.create_table(
        "orders",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("customer_id", sa.BigInteger(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("note", sa.Text()),
    )
    op.create_foreign_key("fk", "orders", "shops", ["shop_id"], ["id"])
'''

EF = '''migrationBuilder.CreateTable(
    name: "Orders",
    columns: table => new
    {
        Id = table.Column<long>(type: "bigint", nullable: false),
        CustomerId = table.Column<long>(type: "bigint", nullable: false),
        Note = table.Column<string>(nullable: true)
    },
    constraints: table =>
    {
        table.PrimaryKey("PK_Orders", x => x.Id);
        table.ForeignKey(
            name: "FK_Orders_Customers_CustomerId",
            column: x => x.CustomerId,
            principalTable: "Customers",
            principalColumn: "Id");
    });
migrationBuilder.AddForeignKey(
    name: "FK",
    table: "Orders",
    column: "ShopId",
    principalTable: "Shops",
    principalColumn: "Id");
'''


def cols(table):
    return {c.name: c for c in table.columns}


class SqlParseTypesTest(unittest.TestCase):
    def test_sql_types_and_refs(self):
        tables, fks = parse_sql(SQL)
        orders = cols(tables[1])
        self.assertEqual((orders["customer_id"].sql_type, orders["customer_id"].ref), ("bigint", "customers"))
        self.assertEqual(orders["total"].sql_type, "numeric(12,2)")
        self.assertIsNone(orders["total"].ref)
        self.assertEqual(cols(tables[0])["full_name"].sql_type, "varchar(200)")
        self.assertIn(("orders", "shop_id", "shops"), fks)

    def test_mssql_bracketed_refs(self):
        tables, _ = parse_sql(MSSQL)
        self.assertEqual(tables[0].name, "Orders")
        c = cols(tables[0])
        self.assertEqual((c["CustomerId"].sql_type, c["CustomerId"].ref, c["CustomerId"].has_fk),
                         ("BIGINT", "Customers", True))
        self.assertEqual(c["Note"].sql_type, "NVARCHAR(MAX)")

    def test_alembic_types_and_refs(self):
        tables, fks = parse_alembic(ALEMBIC)
        c = cols(tables[0])
        self.assertEqual((c["customer_id"].sql_type, c["customer_id"].ref), ("BigInteger", "customers"))
        self.assertEqual(c["note"].sql_type, "Text")
        self.assertIn(("orders", "shop_id", "shops"), fks)

    def test_ef_types_and_refs(self):
        tables, fks = parse_ef(EF)
        c = cols(tables[0])
        self.assertEqual((c["CustomerId"].sql_type, c["CustomerId"].ref), ("bigint", "Customers"))
        self.assertEqual(c["Note"].sql_type, "string")
        self.assertIn(("Orders", "ShopId", "Shops"), fks)

    def test_declared_not_fk(self):
        sql = """COMMENT ON COLUMN audit.target_id IS 'Not A Foreign Key: polymorphic';
COMMENT ON COLUMN public."audit"."trace_id" IS 'it''s not a foreign key: request trace';
COMMENT ON COLUMN audit.empty_id IS 'not a foreign key:  ';
-- COMMENT ON COLUMN audit.skipped_id IS 'not a foreign key: x';
COMMENT ON COLUMN audit.plain_id IS 'something else';"""
        self.assertEqual(declared_not_fk(sql), {("audit", "target_id"), ("audit", "trace_id")})

    def test_declared_not_fk_keeps_comment_marks_inside_strings(self):
        sql = """COMMENT ON COLUMN audit.a_id IS 'not a foreign key: a -- b';
COMMENT ON COLUMN audit.b_id IS 'not a foreign key: /* any */ table'; -- it's polymorphic
/* COMMENT ON COLUMN audit.c_id IS 'not a foreign key: x'; */
COMMENT ON COLUMN audit.d_id IS 'not a foreign key: it''s -- external';"""
        self.assertEqual(declared_not_fk(sql), {("audit", "a_id"), ("audit", "b_id"), ("audit", "d_id")})

    def test_alembic_and_ef_comment(self):
        tables, _ = parse_alembic('''op.create_table("audit",
    sa.Column("trace_id", sa.Text(), comment="not a foreign key: trace"),
    sa.Column("owner_id", sa.Text(), comment="the owner"))''')
        self.assertEqual([c.not_fk for c in tables[0].columns], [True, False])
        tables, _ = parse_ef('''migrationBuilder.CreateTable(
    name: "Audit",
    columns: table => new
    {
        TraceId = table.Column<string>(type: "text", comment: "Not a foreign key: trace"),
        OwnerId = table.Column<string>(type: "text")
    });''')
        self.assertEqual([c.not_fk for c in tables[0].columns], [True, False])

    def test_alembic_comment_wrapped_over_adjacent_literals(self):
        tables, _ = parse_alembic('''op.create_table("audit",
    sa.Column("a_id", sa.Text(), comment="not a foreign key: " "any table"),
    sa.Column("b_id", sa.Text(), comment=(
        "not a foreign "
        'key: any table'
    )),
    sa.Column("empty_id", sa.Text(), comment="not a foreign key: " ""),
    sa.Column("other_id", sa.Text(), comment="the owner", doc="not a foreign key: doc"))''')
        self.assertEqual([c.not_fk for c in tables[0].columns], [True, True, False, False])

    def test_alembic_comment_with_an_escaped_quote(self):
        for literal in (r"'it\'s not a foreign key: x'", r'"the \"trace\": not a foreign key: x"'):
            with self.subTest(literal):
                tables, _ = parse_alembic(f'op.create_table("audit", sa.Column("a_id", sa.Text(), comment={literal}))')
                self.assertTrue(tables[0].columns[0].not_fk)

    def test_alembic_escaped_double_quote(self):
        tables, _ = parse_alembic(r'''op.create_table("orders", sa.Column("customer_id", sa.Integer(), server_default="a\"b"), sa.Column("trace_id", sa.Integer(), comment="not a foreign key: external"))''')
        c = cols(tables[0])
        self.assertFalse(c["customer_id"].not_fk)
        self.assertTrue(c["trace_id"].not_fk)

    def test_alembic_escaped_single_quote(self):
        tables, _ = parse_alembic(r"""op.create_table("orders", sa.Column("customer_id", sa.Integer(), comment='the customer\'s id'), sa.Column("shop_id", sa.Integer(), sa.ForeignKey("shops.id")))""")
        self.assertFalse(cols(tables[0])["customer_id"].has_fk)

    def test_ef_escaped_quote(self):
        tables, _ = parse_ef(r'''migrationBuilder.CreateTable(
    name: "Orders",
    columns: table => new
    {
        customer_id = table.Column<int>(defaultValue: "a\"b"),
        trace_id = table.Column<int>(comment: "not a foreign key: external")
    });''')
        self.assertFalse(cols(tables[0])["customer_id"].not_fk)

    def test_sql_backslash_is_a_plain_character(self):
        tables, _ = parse_sql(r"CREATE TABLE files (folder text DEFAULT 'C:\', owner_id bigint REFERENCES owners(id));")
        c = cols(tables[0])
        self.assertEqual(set(c), {"folder", "owner_id"})
        self.assertTrue(c["owner_id"].has_fk)

    def test_alembic_add_column_and_ef_add_column_comment(self):
        tables, _ = parse_alembic(
            'op.add_column("audit", sa.Column("trace_id", sa.Text(), comment="not a foreign key: trace"))')
        self.assertTrue(tables[0].columns[0].not_fk)
        tables, _ = parse_ef('migrationBuilder.AddColumn<string>(name: "TraceId", table: "Audit", '
                             'comment: "not a foreign key: trace");')
        self.assertTrue(tables[0].columns[0].not_fk)


class TablesLeftTest(unittest.TestCase):
    def test_tables_left_runs_its_statements_in_order(self):
        # Catches: a rebuild (create a new table, drop the old one, rename) read as two created tables.
        sql = ("CREATE TABLE orders_new (id int);\n"
               "DROP TABLE orders;\n"
               "ALTER TABLE orders_new RENAME TO orders;\n")
        self.assertEqual(tables_left(sql), {"orders"})

    def test_tables_left_adds_drops_renames_on_before(self):
        # Catches: names with schema or quotes, a rename of a missing table, a column rename,
        # sp_rename with a third argument, and drops inside comments or string literals.
        sql = '''CREATE TABLE "db".OrderItems (id int);
DROP TABLE IF EXISTS Old, tmp;
ALTER TABLE keep RENAME TO kept;
ALTER TABLE missing RENAME TO other;
ALTER TABLE a RENAME COLUMN x TO y;
EXEC sp_rename 'dbo.audit', 'log';
EXEC sp_rename 'dbo.old_name', 'renamed', 'COLUMN';
UPDATE t SET note = 'DROP TABLE real';
-- DROP TABLE real
'''
        self.assertEqual(tables_left(sql, {"old", "keep", "audit", "real", "old_name"}),
                         {"orderitems", "kept", "log", "real", "old_name"})

    def test_tables_left_reads_the_tsql_spellings_of_sp_rename(self):
        # Catches: EXECUTE, a sys. prefix and N'...' arguments not read, and a column rename still ignored.
        create = "CREATE TABLE dbo.Orders_New (id int);\n"
        cases = {
            "EXEC sp_rename N'dbo.Orders_New', N'Orders';": {"orders"},
            "EXECUTE sp_rename 'Orders_New', 'Orders';": {"orders"},
            "EXEC sys.sp_rename 'dbo.Orders_New', 'Orders';": {"orders"},
            "EXEC sp_rename N'dbo.Orders_New.Total', N'Amount', N'COLUMN';": {"orders_new"},
        }
        for statement, want in cases.items():
            with self.subTest(statement):
                self.assertEqual(tables_left(create + statement), want)


if __name__ == "__main__":
    unittest.main()
