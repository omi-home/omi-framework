"""omi_board.store and schema: conventions, migrations, root checks, backups."""
import os
import re
import sqlite3
import stat
import tempfile
import threading
import unittest
from unittest import mock

from helpers import PLUGIN, make_root, run_cli, run_cli_json
from omi_board import schema, store
from omi_board.store import RootError, open_board


def _columns(conn, tables):
    """Each table's current columns, so a later migration that adds a column does not break the before/after match."""
    return {t: ", ".join(r[1] for r in conn.execute(f"PRAGMA table_info({t})")) for t in tables}


def _rows(conn, columns):
    return {t: [tuple(r) for r in conn.execute(f"SELECT {c} FROM {t} ORDER BY id")] for t, c in columns.items()}


class Store(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_creates_db_with_conventions(self):
        # Catches: a table without PK/timestamps or a reference without a real FK.
        conn = open_board(make_root(self.tmp))
        self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            cols = {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}
            self.assertEqual(cols["id"]["pk"], 1, table)
            self.assertIn("created_at", cols, table); self.assertIn("updated_at", cols, table)
            fks = {r["from"] for r in conn.execute(f"PRAGMA foreign_key_list({table})")}
            self.assertEqual({c for c in cols if c.endswith("_id")} - fks, set(), table)
        conn.close()

    def test_first_open_waits_for_wal_switch(self):
        # Catches (race found after 0.1.0, ~4% of 8 parallel first opens): `PRAGMA journal_mode=WAL` does not wait
        # on busy_timeout while another process holds the write lock, so it failed at once.
        root = make_root(self.tmp)
        (root / ".omi/board").mkdir(parents=True)
        other = sqlite3.connect(root / ".omi/board/board.db", isolation_level=None, check_same_thread=False)
        other.execute("CREATE TABLE x(y)"); other.execute("BEGIN IMMEDIATE")   # another process writing
        timer = threading.Timer(0.3, lambda: (other.execute("COMMIT"), other.close()))
        timer.start()
        try:
            conn = open_board(root)
        finally:
            timer.join()
        self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        conn.close()

    def test_migrate_twice_keeps_data(self):          # Review Focus 5
        root = make_root(self.tmp)
        conn = open_board(root); conn.execute("INSERT INTO projects(name) VALUES ('x')"); conn.commit(); conn.close()
        conn = open_board(root)
        self.assertEqual(schema.migrate(conn), [])
        self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                         list(range(1, len(schema.MIGRATIONS) + 1)))
        self.assertEqual(conn.execute("SELECT count(*) FROM projects").fetchone()[0], 2)
        conn.close()

    def test_newer_board_refuses_to_open(self):
        # Catches: an older omi-board opening a newer board.db and crashing later on an unknown value.
        root = make_root(self.tmp)
        conn = open_board(root)
        conn.execute("INSERT INTO projects(name) VALUES ('keep')")
        newer = len(schema.MIGRATIONS) + 1
        conn.execute("INSERT INTO schema_version(version) VALUES (?)", (newer,))
        conn.commit(); conn.close()
        expected = f"board.db is at schema v{newer}, this omi-board knows v{len(schema.MIGRATIONS)}: update omi-board"
        with self.assertRaisesRegex(RootError, r"^" + re.escape(expected) + r"$") as caught:
            open_board(root)
        self.assertEqual(str(caught.exception), expected)
        raw = sqlite3.connect(root / ".omi/board/board.db")
        try:
            self.assertEqual([r[0] for r in raw.execute("SELECT version FROM schema_version ORDER BY version")],
                             [*range(1, len(schema.MIGRATIONS) + 1), newer])
            self.assertEqual([r[0] for r in raw.execute("SELECT name FROM projects ORDER BY id")],
                             [root.resolve().name, "keep"])
        finally:
            raw.close()
        code, _, err = run_cli(root, "list")
        self.assertEqual(code, 2)
        self.assertEqual(err, f"omi-board: {expected}\n")

    def test_board_at_current_version_opens(self):
        # Catches: a board at the code's version being refused.
        root = make_root(self.tmp)
        conn = open_board(root); conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version ORDER BY version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
        finally:
            conn.close()

    def test_older_board_migrates_on_open(self):
        # Catches: an older board being left unmigrated (or refused) instead of migrating as today.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:2]):
            conn = open_board(root); conn.close()        # the patch has exited: reopening applies the remaining migrations
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version ORDER BY version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
        finally:
            conn.close()

    def _board_at_8(self, with_account, with_profile=False):
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:8]):
            conn = open_board(root)
        if with_account:
            conn.execute("INSERT INTO accounts(name, kind) VALUES ('a', 'subscription')")
        if with_profile:
            conn.execute("INSERT INTO profiles(name, role, harness, model, effort, level, position, enabled)"
                         " VALUES ('mine', 'engineer', 'claudecode', 'sonnet', 'low', 'low', 1, 0)")
        conn.commit(); conn.close()
        return open_board(root)   # applies migration 9

    def test_defaults_migration_turns_defaults_on_for_a_board_with_accounts(self):
        # Catches: an upgraded board reading its default profiles off, so the squad stops picking work.
        conn = self._board_at_8(True)
        rows = conn.execute("SELECT name, role, harness, model, effort, level, position, enabled FROM profiles"
                            " ORDER BY id").fetchall()
        conn.close()
        from omi_board import squad_config as sc
        self.assertEqual([tuple(r)[:7] for r in rows if r["role"] != "quality-control-engineer"],
                         [tuple(p[k] for k in ("name", "role", "harness", "model", "effort", "level", "position"))
                          for p in sc.DEFAULT_PROFILES])
        self.assertTrue(all(r["enabled"] == (0 if r["role"] == "quality-control-engineer" else 1) for r in rows))

    def test_defaults_migration_leaves_a_fresh_board_alone(self):
        conn = self._board_at_8(False)
        self.assertEqual(conn.execute("SELECT count(*) FROM profiles").fetchone()[0], 0)
        conn.close()

    def test_defaults_migration_keeps_existing_profiles(self):
        conn = self._board_at_8(True, with_profile=True)
        self.assertEqual([(r[0], r[1]) for r in conn.execute("SELECT name, enabled FROM profiles WHERE name='mine'")], [("mine", 0)])
        conn.close()

    def test_migration_adds_quality_control_role(self):
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:9]):
            conn = open_board(root)
            conn.execute("INSERT INTO accounts(name, kind) VALUES ('mine-account', 'subscription')")
            account_id = conn.execute("SELECT id FROM accounts WHERE name='mine-account'").fetchone()[0]
            conn.execute("INSERT INTO profiles(name, role, harness, model, effort, account_id, level, position, enabled)"
                         " VALUES ('mine-engineer', 'engineer', 'claudecode', 'sonnet', 'medium', ?, 'medium', 1, 0)",
                         (account_id,))
            conn.execute("INSERT INTO profiles(name, role, harness, model, effort, level, position, enabled)"
                         " VALUES ('mine-reviewer', 'reviewer', 'claudecode', 'opus', 'high', 'high', 1, 0)")
            before = [tuple(r) for r in conn.execute("SELECT * FROM profiles ORDER BY id")]
            conn.commit()
            conn.close()
        conn = open_board(root)
        rows = {r["name"]: r for r in conn.execute("SELECT * FROM profiles")}
        after = [tuple(r) for r in conn.execute("SELECT * FROM profiles WHERE name!='quality-control-engineer' ORDER BY id")]
        self.assertEqual(after, before)
        self.assertEqual(rows["mine-engineer"]["account_id"], account_id)
        qc = rows["quality-control-engineer"]
        self.assertEqual((qc["role"], qc["harness"], qc["model"], qc["effort"], qc["level"], qc["position"], qc["enabled"]),
                         ("quality-control-engineer", "claudecode", "opus", "high", "high", 1, 0))
        conn.close()

    def test_kind_migration_keeps_every_row(self):
        # Catches: rebuilding items for the wider kind CHECK losing rows, keys, foreign keys or indexes.
        root = make_root(self.tmp)
        plan = PLUGIN / "tests/fixtures/plan.md"
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:1]):
            run_cli(root, "milestone", "add", "M1")
            run_cli_json(root, "import-plan", str(plan), "--repo", "sandbox/api")                       # OMI-1..4: files, links, deps
            run_cli(root, "add", "bug", "B", "--parent", "OMI-1")               # OMI-5
            run_cli(root, "edit", "OMI-2", "--milestone", "M1"); run_cli(root, "label", "OMI-2", "api")
            run_cli(root, "move", "OMI-3", "--stage", "running"); run_cli(root, "lock", "OMI-3")
            run_cli(root, "queue", "add", "OMI-2")
            run_cli(root, "agent-run", "add", "OMI-3", "--slot", "eng-1", "--cost", "0.5")
            run_cli(root, "finding", "add", "--item", "OMI-3", "--file", "b.py", "--line", "3", "--severity", "nit",
                    "--text", "x")
            conn = open_board(root)
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")], [1])
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('schema_version') AND name NOT LIKE 'sqlite_%'")]
            columns = _columns(conn, tables)
            dump = lambda c: _rows(c, columns)
            index_sql = lambda c: sorted(r[0] for r in c.execute(
                "SELECT sql, tbl_name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL") if r[1] in tables)
            before, indexes = dump(conn), index_sql(conn)
            conn.close()
        conn = open_board(root)
        self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                         list(range(1, len(schema.MIGRATIONS) + 1)))
        self.assertEqual(dump(conn), before)
        self.assertEqual(index_sql(conn), indexes)
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        fks = {(r["from"], r["table"]) for r in conn.execute("PRAGMA foreign_key_list(items)")}
        self.assertEqual(fks, {("project_id", "projects"), ("parent_item_id", "items"), ("milestone_id", "milestones")})
        self.assertEqual({r["table"] for r in conn.execute("PRAGMA foreign_key_list(item_files)")}, {"items"})
        conn.close()
        self.assertEqual(run_cli_json(root, "add", "epic", "E")["key"], "OMI-6")
        self.assertEqual(run_cli_json(root, "show", "OMI-3")["depends_on"], ["OMI-2"])

    def test_cancelled_migration_keeps_every_row_and_accepts_cancelled(self):
        # Catches: the items rebuild for the wider status CHECK losing rows, keys, indexes or foreign keys,
        # or the migrated board still refusing `cancelled`.
        root = make_root(self.tmp)
        previous = len(schema.MIGRATIONS) - 1
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:previous]):
            run_cli_json(root, "import-plan", str(PLUGIN / "tests/fixtures/plan.md"), "--repo", "sandbox/api")
            run_cli(root, "move", "OMI-3", "--stage", "running"); run_cli(root, "lock", "OMI-3")
            run_cli(root, "queue", "add", "OMI-2")
            run_cli(root, "finding", "add", "--item", "OMI-3", "--file", "b.py", "--line", "3", "--severity", "nit",
                    "--text", "x")
            conn = open_board(root)
            try:
                self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                                 list(range(1, previous + 1)))
                tables = [r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('schema_version') AND name NOT LIKE 'sqlite_%'")]
                columns = _columns(conn, tables)
                before = _rows(conn, columns)
                indexes = sorted(r[0] for r in conn.execute(
                    "SELECT sql, tbl_name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL") if r[1] in tables)
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("UPDATE items SET status='cancelled' WHERE key='OMI-2'")
            finally:
                conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
            self.assertEqual(_rows(conn, columns), before)
            self.assertEqual(sorted(r[0] for r in conn.execute(
                "SELECT sql, tbl_name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL") if r[1] in tables), indexes)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertIn("'cancelled'", conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='items'").fetchone()[0])
            conn.execute("UPDATE items SET status='cancelled' WHERE key='OMI-2'")
            self.assertEqual(conn.execute("SELECT status FROM items WHERE key='OMI-2'").fetchone()[0], "cancelled")
        finally:
            conn.close()

    def test_documents_migration_keeps_a_020_board(self):
        # Catches: the documents migration losing items, links or runs of a board created by omi-board 0.2.0.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:2]):
            run_cli_json(root, "import-plan", str(PLUGIN / "tests/fixtures/plan.md"), "--repo", "sandbox/api")
            run_cli(root, "add", "epic", "E")
            run_cli(root, "agent-run", "add", "OMI-3", "--slot", "eng-1", "--cost", "0.5")
            conn = open_board(root)
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('schema_version') AND name NOT LIKE 'sqlite_%'")]
            columns = _columns(conn, tables)
            before = _rows(conn, columns)
            conn.close()
        self.assertTrue(before["items"] and before["item_links"] and before["agent_runs"])
        conn = open_board(root)
        self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                         list(range(1, len(schema.MIGRATIONS) + 1)))
        self.assertEqual(_rows(conn, columns), before)
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual({r["table"] for r in conn.execute("PRAGMA foreign_key_list(documents)")},
                         {"projects", "document_versions", "documents"})
        conn.close()

    def test_upgraded_board_accepts_stage_waiting(self):
        # Catches: the stage CHECK of an upgraded or draft-4 board refusing `waiting`.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:3]):
            run_cli(root, "add", "task", "T")
        self.assertEqual(run_cli(root, "move", "OMI-1", "--stage", "waiting")[0], 0)
        conn = open_board(root)
        self.assertEqual(conn.execute("SELECT stage FROM items").fetchone()[0], "waiting")
        conn.execute("UPDATE items SET stage = NULL")
        # a board that applied a draft of migration 4 (stage CHECK without `waiting`)
        conn.execute("PRAGMA foreign_keys=OFF")
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='items'").fetchone()[0]
        conn.execute(re.sub(r'TABLE "?items"?', "TABLE items_new", sql, count=1).replace(",'waiting'", ""))
        conn.execute("INSERT INTO items_new SELECT * FROM items")
        conn.execute("DROP TABLE items")
        conn.execute("ALTER TABLE items_new RENAME TO items")
        conn.close()
        conn = open_board(root)
        self.assertIn("'waiting'", conn.execute("SELECT sql FROM sqlite_master WHERE name='items'").fetchone()[0])
        conn.close()
        self.assertEqual(run_cli(root, "move", "OMI-1", "--stage", "waiting")[0], 0)

    def test_squad_settings_migration_keeps_rows_and_takes_account_pick(self):
        # Catches: the key CHECK of an existing board refusing account_pick, or the rebuild dropping settings.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:4]):
            conn = open_board(root)
            conn.execute("INSERT INTO squad_settings(key, value) VALUES ('max_parallel', '3'), ('runner', 'docker')")
            before = [tuple(r) for r in conn.execute("SELECT id, key, value, created_at, updated_at FROM squad_settings")]
            conn.close()
        # Closed here, not by addCleanup: cleanups run after tearDown, and Windows cannot remove an open board.db.
        conn = open_board(root)
        try:
            self.assertEqual([tuple(r) for r in conn.execute(
                "SELECT id, key, value, created_at, updated_at FROM squad_settings ORDER BY id")], before)
            conn.execute("INSERT INTO squad_settings(key, value) VALUES ('account_pick', 'round_robin')")
            self.assertEqual(conn.execute("SELECT value FROM squad_settings WHERE key='account_pick'").fetchone()[0],
                             "round_robin")
        finally:
            conn.close()

    def test_gate_slots_migration_keeps_settings_and_takes_gate_slots(self):
        # Catches: the key CHECK of an existing board refusing gate_slots, or the rebuild dropping settings rows.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:6]):
            conn = open_board(root)
            conn.execute("INSERT INTO squad_settings(key, value) VALUES ('max_parallel', '3'), ('account_pick', 'least_used')")
            before = [tuple(r) for r in conn.execute("SELECT id, key, value, created_at, updated_at FROM squad_settings")]
            conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([tuple(r) for r in conn.execute(
                "SELECT id, key, value, created_at, updated_at FROM squad_settings ORDER BY id")], before)
            conn.execute("INSERT INTO squad_settings(key, value) VALUES ('gate_slots', '3')")
            self.assertEqual(conn.execute("SELECT value FROM squad_settings WHERE key='gate_slots'").fetchone()[0], "3")
        finally:
            conn.close()

    def test_risk_medium_migration_keeps_rows_and_takes_medium(self):
        # Catches: the risk CHECK of an existing board refusing medium, or the items rebuild losing rows, their risk,
        # their links to other tables, or the items indexes.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:5]):
            run_cli_json(root, "import-plan", str(PLUGIN / "tests/fixtures/plan.md"), "--repo", "sandbox/api")
            run_cli(root, "edit", "OMI-2", "--level", "low")
            run_cli(root, "agent-run", "add", "OMI-3", "--slot", "eng-1", "--cost", "0.5")
            conn = open_board(root)
            try:
                tables = [r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('schema_version')"
                    " AND name NOT LIKE 'sqlite_%'")]
                columns = _columns(conn, tables)
                before = _rows(conn, columns)
                indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
            finally:
                conn.close()
        risks = [r[columns["items"].split(", ").index("risk")] for r in before["items"]]
        self.assertLessEqual({"low", "high"}, set(risks))
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
            self.assertEqual(_rows(conn, columns), before)
            self.assertEqual({r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}, indexes)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            conn.execute("UPDATE items SET risk='medium' WHERE key='OMI-2'")
            self.assertEqual(conn.execute("SELECT risk FROM items WHERE key='OMI-2'").fetchone()[0], "medium")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE items SET risk='extreme' WHERE key='OMI-2'")
        finally:
            conn.close()

    def test_draft_migration_4_board_gets_late_columns_before_items_rebuild(self):
        # Catches: migration 6 copying items with `SELECT *` from a board that applied a draft of migration 4
        # (no items.level yet), so the board no longer opens.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:4]):
            run_cli(root, "add", "task", "T", "--risk", "high")
        conn = sqlite3.connect(root / ".omi/board/board.db", isolation_level=None)
        conn.execute("ALTER TABLE items DROP COLUMN level")
        conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([tuple(r) for r in conn.execute("SELECT key, risk, level FROM items").fetchall()], [("OMI-1", "high", None)])
            self.assertIn("'medium','high'", conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='items'").fetchone()[0])
        finally:
            conn.close()

    def test_migration_adds_source_default_run(self):
        # Catches: a board from before the sample source losing its quota samples or failing to open, or its old
        # samples left without a source.
        root = make_root(self.tmp)
        conn = open_board(root)
        conn.execute("INSERT INTO accounts(name, kind) VALUES ('A', 'subscription')")
        conn.execute("INSERT INTO account_usage_samples(account_id, window, utilization, resets_at, status,"
                     " observed_at) VALUES (1, 'five_hour', 0.2, '2026-12-07T13:00:00.000Z', 'allowed',"
                     " '2026-12-07T10:00:00.000Z')")
        conn.execute("ALTER TABLE account_usage_samples DROP COLUMN source")
        conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([tuple(r) for r in conn.execute("SELECT window, source FROM account_usage_samples")],
                             [("five_hour", "run")])
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE account_usage_samples SET source='guess'")
        finally:
            conn.close()

    def test_profiles_enabled_column(self):
        # Catches: a board from before profiles.enabled opening without the column, or with a profile left off.
        root = make_root(self.tmp)
        conn = open_board(root)
        conn.execute("INSERT INTO profiles(name, role, harness, model, effort, level, position) VALUES ('a','engineer','claudecode','m','low','low',1)")
        conn.execute("ALTER TABLE profiles DROP COLUMN enabled")
        conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([tuple(r) for r in conn.execute("SELECT name, enabled FROM profiles WHERE name='a'")], [("a", 1)])
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE profiles SET enabled=2")
        finally:
            conn.close()

    def test_migration_8_keeps_squad_settings(self):
        # Catches: the squad_settings rebuild for quota_refresh_minutes losing a stored setting.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:7]):
            conn = open_board(root)
            conn.execute("INSERT INTO squad_settings(key, value) VALUES ('gate_slots', '3')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO squad_settings(key, value) VALUES ('quota_refresh_minutes', '5')")
            conn.close()
        conn = open_board(root)
        try:
            conn.execute("INSERT INTO squad_settings(key, value) VALUES ('quota_refresh_minutes', '5')")
            self.assertEqual([tuple(r) for r in conn.execute("SELECT key, value FROM squad_settings ORDER BY id")],
                             [("gate_slots", "3"), ("quota_refresh_minutes", "5")])
        finally:
            conn.close()

    def test_migration_4_from_0_3_1_board(self):
        # Catches: the squad settings migration losing items, runs or documents of a board created by omi-board 0.3.1.
        root = make_root(self.tmp)
        spec = root / "docs/specs/shop.md"
        spec.parent.mkdir(parents=True)
        spec.write_text("# Shop\n", encoding="utf-8")
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:3]):
            run_cli_json(root, "import-plan", str(PLUGIN / "tests/fixtures/plan.md"), "--repo", "sandbox/api")
            run_cli(root, "agent-run", "add", "OMI-3", "--slot", "eng-1", "--cost", "0.5")
            self.assertEqual(run_cli(root, "doc", "sync")[0], 0)
            conn = open_board(root)
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('schema_version') AND name NOT LIKE 'sqlite_%'")]
            columns = _columns(conn, tables)
            before = _rows(conn, columns)
            conn.close()
        self.assertTrue(before["items"] and before["agent_runs"] and before["documents"] and before["document_versions"])
        conn = open_board(root)
        self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")], list(range(1, len(schema.MIGRATIONS) + 1)))
        self.assertEqual(_rows(conn, columns), before)
        self.assertEqual([r[0] for r in conn.execute("SELECT account FROM agent_runs")], [None])
        new = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertLessEqual({"squad_settings", "accounts", "account_models", "account_usage_samples", "profiles",
                              "settings_events"}, new)
        self.assertIn("account", [r["name"] for r in conn.execute("PRAGMA table_info(agent_runs)")])
        self.assertEqual({r["table"] for r in conn.execute("PRAGMA foreign_key_list(profiles)")}, {"accounts"})
        for table in ("account_models", "account_usage_samples"):
            fks = conn.execute(f"PRAGMA foreign_key_list({table})").fetchall()
            self.assertEqual([(r["table"], r["on_delete"]) for r in fks], [("accounts", "CASCADE")], table)
        self.assertNotIn("harness", [r["name"] for r in conn.execute("PRAGMA table_info(accounts)")])
        self.assertEqual(conn.execute("SELECT count(*) FROM squad_settings").fetchone()[0], 0)
        conn.execute("INSERT INTO squad_settings(key, value) VALUES ('quota_threshold', '80')")
        with self.assertRaises(sqlite3.IntegrityError):    # an api account needs a protocol
            conn.execute("INSERT INTO accounts(name, kind) VALUES ('a', 'api')")
        with self.assertRaises(sqlite3.IntegrityError):    # a subscription has none
            conn.execute("INSERT INTO accounts(name, kind, protocol) VALUES ('s', 'subscription', 'google')")
        conn.execute("INSERT INTO accounts(name, kind, protocol) VALUES ('a', 'api', 'openai-chat')")  # base URL: code
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO squad_settings(key, value) VALUES ('colour', 'x')")
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        conn.close()

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_open_board_makes_db_files_private(self):
        # Catches: account secrets (plain text off Windows) readable by other users of the machine.
        root = make_root(self.tmp)
        open_board(root).close()
        conn = open_board(root)
        for name in ("board.db", "board.db-wal", "board.db-shm"):
            path = root / ".omi/board" / name
            if path.exists():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, name)
        self.assertTrue((root / ".omi/board/board.db").exists())
        conn.close()

    def test_refuses_repo_root_and_bad_prefix(self):
        root = make_root(self.tmp); (root / ".git").mkdir()
        self.assertEqual(run_cli(root, "backup")[0], 2)
        root2 = make_root(tempfile.mkdtemp(dir=self.tmp), {"version": 1, "board": {"idPrefix": "omi"}})
        code, _, err = run_cli(root2, "backup")
        self.assertEqual(code, 2); self.assertIn("board.idPrefix 'omi'", err)

    def test_id_prefix_default_and_setting(self):
        self.assertEqual(store.id_prefix(make_root(self.tmp)), "OMI")
        root2 = make_root(tempfile.mkdtemp(dir=self.tmp), {"version": 1, "board": {"idPrefix": "SHOP2"}})
        self.assertEqual(store.id_prefix(root2), "SHOP2")

    def test_backup_keeps_ten(self):
        root = make_root(self.tmp)
        for _ in range(12):
            store.backup(root)     # names must differ: include microseconds when the second repeats
        self.assertEqual(len(list((root / ".omi/board/backups").glob("board-*.db"))), 10)
        if os.name != "nt":   # a backup holds the same plain-text secrets as board.db
            for path in (root / ".omi/board/backups").glob("board-*.db"):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)

    def test_backup_cli_json(self):
        root = make_root(self.tmp)
        code, out, _ = run_cli(root, "backup", "--json")
        self.assertEqual(code, 0); self.assertIn("board-", out)

    def test_docs_list_every_table(self):
        # Catches: a schema change that forgets docs/database/board.md.
        conn = open_board(make_root(self.tmp))
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        conn.close()
        doc = (PLUGIN / "docs/database/board.md").read_text(encoding="utf-8")
        self.assertRegex(doc, r"```mermaid\s+erDiagram")
        for table in tables:
            self.assertRegex(doc, rf"\b{re.escape(table)}\b", table)


if __name__ == "__main__":
    unittest.main()
