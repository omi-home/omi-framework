"""omi_board.shared.adapters.sqlite.schema: migrations."""
import re
import sqlite3
import tempfile
import unittest
from unittest import mock

from helpers import PLUGIN, make_root, run_cli, run_cli_json
from omi_board.shared.adapters.sqlite import schema
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import RootError


def _columns(conn, tables):
    """Each table's current columns, so a later migration that adds a column does not break the before/after match."""
    return {t: ", ".join(r[1] for r in conn.execute(f"PRAGMA table_info({t})")) for t in tables}


def _rows(conn, columns):
    return {t: [tuple(r) for r in conn.execute(f"SELECT {c} FROM {t} ORDER BY id")] for t, c in columns.items()}


def _seed_board(conn):
    """Plain-SQL rows an old board holds (feature OMI-1, tasks OMI-2/OMI-3, a bug OMI-4/OMI-5 as in the
    plan fixture): files, links, a dependency, a lock, a queue row, a run and a finding. Only columns
    present since v1 are named, so the same seed works at every patched version. The queue row is
    inserted last (row id order is queue order) and the finding needs its number/key."""
    conn.execute("INSERT INTO milestones(project_id, name) VALUES (1, 'M1')")
    conn.execute("INSERT INTO items(project_id, number, key, kind, title, status, priority, risk, repo_path, parent_item_id, milestone_id, plan_path, plan_task_number)"
                 " VALUES (1, 1, 'OMI-1', 'feature', 'Shop', 'in_progress', 'p2', NULL, 'sandbox/api', NULL, 1, 'docs/plans/shop.md', 0),"
                 " (1, 2, 'OMI-2', 'task', 'Alpha', 'todo', 'p2', 'low', 'sandbox/api', 1, 1, 'docs/plans/shop.md', 1),"
                 " (1, 3, 'OMI-3', 'task', 'Beta', 'in_progress', 'p2', 'high', 'sandbox/api', 1, 1, 'docs/plans/shop.md', 2),"
                 " (1, 4, 'OMI-4', 'task', 'Gamma', 'todo', 'p2', NULL, 'sandbox/api', 1, 1, 'docs/plans/shop.md', 3),"
                 " (1, 5, 'OMI-5', 'bug', 'B', 'todo', 'p2', NULL, NULL, 1, NULL, NULL, NULL)")
    conn.execute("UPDATE items SET stage='running' WHERE key='OMI-3'")
    conn.execute("INSERT INTO item_files(item_id, path, action) VALUES"
                 " (2, 'a.py', 'create'), (2, 'b.py', 'modify'), (3, 'b.py', 'modify'), (4, 'c.py', 'create')")
    conn.execute("INSERT INTO item_links(item_id, kind, target) VALUES"
                 " (1, 'plan', 'docs/plans/shop.md'), (2, 'plan', 'docs/plans/shop.md'), (3, 'plan', 'docs/plans/shop.md')")
    conn.execute("INSERT INTO item_dependencies(item_id, depends_on_item_id) VALUES (3, 2)")
    conn.execute("INSERT INTO item_labels(item_id, label) VALUES (2, 'api')")
    conn.execute("INSERT INTO file_locks(item_id, repo_path, path) VALUES (3, 'sandbox/api', 'b.py')")
    conn.execute("INSERT INTO merge_queue(item_id) VALUES (2)")
    conn.execute("INSERT INTO agent_runs(item_id, slot, cost_usd) VALUES (3, 'eng-1', 0.5)")
    conn.execute("INSERT INTO findings(number, key, found_in_item_id, repo_path, file_path, line_start, severity, text)"
                 " VALUES (1, 'F-1', 3, 'sandbox/api', 'b.py', 3, 'nit', 'x')")
    conn.commit()


class Schema(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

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
        return open_board(root)

    def test_defaults_migration_turns_defaults_on_for_a_board_with_accounts(self):
        # Catches: an upgraded board reading its default profiles off, so the squad stops picking work.
        conn = self._board_at_8(True)
        rows = conn.execute("SELECT name, role, harness, model, effort, level, position, enabled FROM profiles"
                            " ORDER BY id").fetchall()
        conn.close()
        from omi_board.profiles.domain.defaults import DEFAULT_PROFILES
        self.assertEqual([tuple(r)[:7] for r in rows if r["role"] != "quality-control-engineer"],
                         [tuple(p[k] for k in ("name", "role", "harness", "model", "effort", "level", "position"))
                          for p in DEFAULT_PROFILES])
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
            cols = ", ".join(r[1] for r in conn.execute("PRAGMA table_info(profiles)"))
            before = [tuple(r) for r in conn.execute(f"SELECT {cols} FROM profiles ORDER BY id")]
            conn.commit()
            conn.close()
        conn = open_board(root)
        rows = {r["name"]: r for r in conn.execute("SELECT * FROM profiles")}
        after = [tuple(r) for r in conn.execute(
            f"SELECT {cols} FROM profiles WHERE name!='quality-control-engineer' ORDER BY id")]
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
            conn = open_board(root)
            _seed_board(conn)   # OMI-1..5: files, links, deps, lock, queue, run, finding (plain SQL: v1 has no origin yet)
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
        previous = 11   # before migration 12 (status `cancelled`); later migrations (13+) do not change it
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:previous]):
            conn = open_board(root)
            _seed_board(conn)   # plain SQL: the v11 board predates item_files.origin (no CLI replace_files)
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

    def test_origin_migration_keeps_every_row(self):
        # Catches: migration 13 rebuilding item_files losing rows, ids or the (item_id, path) uniqueness,
        # or not defaulting pre-existing rows to origin='plan' (a typo in its column list drops every task's Files).
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:12]):
            conn = open_board(root)
            conn.execute("INSERT INTO items(project_id, number, key, kind, title, priority) VALUES (1, 1, 'OMI-1', 'task', 'T', 'p2')")
            conn.execute("INSERT INTO item_files(item_id, path, action) VALUES (1, 'a.py', 'create'), (1, 'b.py', 'modify')")
            conn.execute("INSERT INTO items(project_id, number, key, kind, title, priority) VALUES (1, 2, 'OMI-2', 'task', 'U', 'p2')")
            conn.execute("INSERT INTO item_files(item_id, path, action) VALUES (2, 'a.py', 'test')")
            conn.commit()
            before = [tuple(r) for r in conn.execute("SELECT id, item_id, path, action FROM item_files ORDER BY id")]
            conn.close()
        self.assertEqual(len(before), 3)
        self.assertTrue(before)
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
            after = [tuple(r) for r in conn.execute("SELECT id, item_id, path, action FROM item_files ORDER BY id")]
            self.assertEqual(after, before)
            self.assertEqual([r[0] for r in conn.execute("SELECT origin FROM item_files ORDER BY id")],
                             ["plan"] * len(before))
            self.assertIn("origin", [r["name"] for r in conn.execute("PRAGMA table_info(item_files)")])
            with self.assertRaises(sqlite3.IntegrityError):   # (item_id, path) still unique
                conn.execute("INSERT INTO item_files(item_id, path, action) VALUES (1, 'a.py', 'modify')")
            with self.assertRaises(sqlite3.IntegrityError):   # origin CHECK
                conn.execute("INSERT INTO item_files(item_id, path, action, origin) VALUES (1, 'c.py', 'modify', 'x')")
            conn.execute("INSERT INTO item_files(item_id, path, action, origin) VALUES (1, 'c.py', 'modify', 'scope')")
            self.assertEqual(conn.execute("SELECT origin FROM item_files WHERE path='c.py'").fetchone()[0], "scope")
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            conn.close()

    def test_migration_14_sets_quota_source(self):
        # Catches: migration 14 losing window samples when it widens their CHECK, or setting a source on api accounts.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:13]):
            conn = open_board(root)
            conn.execute("INSERT INTO accounts(name, kind) VALUES ('sub', 'subscription')")
            conn.execute("INSERT INTO accounts(name, kind, protocol, base_url) VALUES"
                         " ('key', 'api', 'openai-chat', 'https://x.example/v1')")
            conn.execute("INSERT INTO account_usage_samples(account_id, window, utilization, resets_at, status,"
                         " observed_at, source) VALUES (1, 'five_hour', 0.2, 'r1', 'allowed', 'o1', 'read'),"
                         " (1, 'seven_day', 0.7, 'r2', 'allowed', 'o2', 'endpoint')")
            conn.commit()
            before = [tuple(r) for r in conn.execute("SELECT * FROM account_usage_samples ORDER BY id")]
            conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
            self.assertEqual([tuple(r) for r in conn.execute("SELECT name, quota_source, min_balance, quota_url"
                                                             " FROM accounts ORDER BY id")],
                             [("sub", "claude-subscription", None, None), ("key", None, None, None)])
            self.assertEqual([tuple(r) for r in conn.execute("SELECT * FROM account_usage_samples ORDER BY id")],
                             before)
            self.assertIn("account_usage_samples_account_window", [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='account_usage_samples'")])
            conn.execute("INSERT INTO account_usage_samples(account_id, window, utilization, status, observed_at)"
                         " VALUES (2, 'hourly', 0.1, 'allowed', 'o3')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO account_usage_samples(account_id, window, utilization, status,"
                             " observed_at) VALUES (2, 'daily', 0.1, 'allowed', 'o3')")
            conn.execute("INSERT INTO account_balance_samples(account_id, amount, unit, observed_at, source)"
                         " VALUES (2, 58.5, 'tokens', 'o4', 'endpoint')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO account_balance_samples(account_id, amount, unit, observed_at, source)"
                             " VALUES (2, 1, 'tokens', 'o4', 'run')")
            self.assertIn("account_balance_samples_account_observed", [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='account_balance_samples'")])
            conn.execute("DELETE FROM accounts WHERE name='key'")   # cascades to both sample tables
            self.assertEqual(conn.execute("SELECT count(*) FROM account_balance_samples").fetchone()[0], 0)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            conn.close()

    def test_documents_migration_keeps_a_020_board(self):
        # Catches: the documents migration losing items, links or runs of a board created by omi-board 0.2.0.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:2]):
            conn = open_board(root)
            _seed_board(conn)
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
        # Catches: the stage CHECK of an upgraded board refusing `waiting`.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:3]):
            conn = open_board(root)
            conn.execute("INSERT INTO items(project_id, number, key, kind, title)"
                         " VALUES (1, 1, 'OMI-1', 'task', 'T')")
            conn.commit()
            conn.close()
        self.assertEqual(run_cli(root, "move", "OMI-1", "--stage", "waiting")[0], 0)
        conn = open_board(root)
        self.assertEqual(conn.execute("SELECT stage FROM items").fetchone()[0], "waiting")
        conn.close()

    def test_draft_migration_4_board_accepts_stage_waiting(self):
        # Catches: a board that applied a draft of migration 4 (stage CHECK without `waiting`) refusing `waiting`.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:4]):
            conn = open_board(root)
        conn.execute("INSERT INTO items(project_id, number, key, kind, title) VALUES (1, 1, 'OMI-1', 'task', 'T')")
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
            conn = open_board(root)
            _seed_board(conn)
            conn.execute("UPDATE items SET level='low' WHERE key='OMI-2'"); conn.commit()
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
            # Every index is kept (later migrations may add their own).
            self.assertLessEqual(indexes, {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")})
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
            conn = open_board(root)
            conn.execute("INSERT INTO items(project_id, number, key, kind, title, risk)"
                         " VALUES (1, 1, 'OMI-1', 'task', 'T', 'high')")
            conn.commit()
            conn.close()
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

    def test_quality_control_docker_migration_keeps_settings_and_takes_the_key(self):
        # Catches: the key CHECK of an existing board refusing quality_control_docker, or the rebuild dropping or
        # restamping settings rows.
        root = make_root(self.tmp)
        rows = "SELECT id, key, value, created_at, updated_at FROM squad_settings ORDER BY id"
        add = "INSERT INTO squad_settings(key, value) VALUES ('quality_control_docker', 'on')"
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:14]):
            conn = open_board(root)
            conn.execute("INSERT INTO squad_settings(id, key, value, created_at, updated_at)"
                         " VALUES (7, 'gate_slots', '3', '2026-01-01T00:00:00.000Z', '2026-01-02T00:00:00.000Z')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(add)
            conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([tuple(r) for r in conn.execute(rows)],
                             [(7, "gate_slots", "3", "2026-01-01T00:00:00.000Z", "2026-01-02T00:00:00.000Z")])
            conn.execute(add)
            self.assertEqual(conn.execute("SELECT value FROM squad_settings WHERE key='quality_control_docker'")
                             .fetchone()[0], "on")
        finally:
            conn.close()

    def test_quota_stop_migration_keeps_settings_and_takes_the_key(self):
        # Catches: the key CHECK of an existing board refusing quota_stop, or the rebuild dropping or
        # restamping settings rows.
        root = make_root(self.tmp)
        rows = "SELECT id, key, value, created_at, updated_at FROM squad_settings ORDER BY id"
        add = "INSERT INTO squad_settings(key, value) VALUES ('quota_stop', 'on')"
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:23]):
            conn = open_board(root)
            conn.execute("INSERT INTO squad_settings(id, key, value, created_at, updated_at)"
                         " VALUES (7, 'gate_slots', '3', '2026-01-01T00:00:00.000Z', '2026-01-02T00:00:00.000Z')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(add)
            conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([tuple(r) for r in conn.execute(rows)],
                             [(7, "gate_slots", "3", "2026-01-01T00:00:00.000Z", "2026-01-02T00:00:00.000Z")])
            conn.execute(add)
            self.assertEqual(conn.execute("SELECT value FROM squad_settings WHERE key='quota_stop'")
                             .fetchone()[0], "on")
        finally:
            conn.close()

    def test_migration_4_from_0_3_1_board(self):
        # Catches: the squad settings migration losing items, runs or documents of a board created by omi-board 0.3.1.
        root = make_root(self.tmp)
        spec = root / "docs/specs/shop.md"
        spec.parent.mkdir(parents=True)
        spec.write_text("# Shop\n", encoding="utf-8")
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:3]):
            conn = open_board(root)
            _seed_board(conn)
            conn.execute("INSERT INTO documents(project_id, path, kind, title) VALUES (1, 'docs/plans/shop.md', 'plan', 'Shop')")
            conn.execute("INSERT INTO document_versions(document_id, number, sha256, content)"
                         " VALUES (1, 1, 'abc', '# Shop\n')")
            conn.commit()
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

    def test_live_signs_migration_keeps_rows_and_takes_one_sign_per_item(self):
        # Catches: migration 16 losing items of a v15 board, or two signs for one item being kept.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:15]):
            conn = open_board(root)
            conn.execute("INSERT INTO items(project_id, number, key, kind, title, priority)"
                         " VALUES (1, 1, 'OMI-1', 'task', 'T', 'p2')")
            before = [tuple(r) for r in conn.execute("SELECT id, key, title FROM items ORDER BY id")]
            conn.commit()
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                             list(range(1, 16)))
            conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
            self.assertEqual([tuple(r) for r in conn.execute("SELECT id, key, title FROM items ORDER BY id")],
                             before)
            item_id = conn.execute("SELECT id FROM items WHERE key='OMI-1'").fetchone()[0]
            conn.execute("INSERT INTO live_signs(item_id, state, signed_at) VALUES (?, 'working', 't1')", (item_id,))
            with self.assertRaises(sqlite3.IntegrityError):   # one sign per item
                conn.execute("INSERT INTO live_signs(item_id, state, signed_at) VALUES (?, 'waiting_slot', 't2')",
                             (item_id,))
            conn.execute("INSERT INTO items(project_id, number, key, kind, title, priority)"
                         " VALUES (1, 2, 'OMI-2', 'task', 'U', 'p2')")
            other_id = conn.execute("SELECT id FROM items WHERE key='OMI-2'").fetchone()[0]
            conn.commit()
            with self.assertRaisesRegex(sqlite3.IntegrityError, "CHECK"):   # state CHECK (a real item, so only the CHECK can refuse)
                conn.execute("INSERT INTO live_signs(item_id, state, signed_at) VALUES (?, 'idle', 't3')",
                             (other_id,))
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            conn.close()

    def test_migration_17_keeps_samples_and_accepts_monthly(self):
        # Catches: the samples rebuild losing or renumbering rows, their index or their cascade, or refusing monthly.
        root = make_root(self.tmp)
        rows = "SELECT * FROM account_usage_samples ORDER BY id"
        index = "SELECT sql FROM sqlite_master WHERE name='account_usage_samples_account_window'"
        add = ("INSERT INTO account_usage_samples(account_id, window, utilization, status, observed_at)"
               " VALUES (1, ?, 0.6, 'allowed', 'o3')")
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:16]):
            conn = open_board(root)
            conn.execute("INSERT INTO accounts(name, kind) VALUES ('A', 'subscription')")
            conn.execute("INSERT INTO account_usage_samples(id, account_id, window, utilization, resets_at, status,"
                         " observed_at, source, created_at, updated_at) VALUES"
                         " (3, 1, 'five_hour', 0.2, 'r1', 'allowed', 'o1', 'run', 'c1', 'u1'),"
                         " (8, 1, 'weekly', 0.7, NULL, 'rejected', 'o2', 'endpoint', 'c2', 'u2')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(add, ("monthly",))
            before = [dict(r) for r in conn.execute(rows)]
            index_before = conn.execute(index).fetchone()[0]
            conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([dict(r) for r in conn.execute(rows)], before)
            self.assertEqual([r["id"] for r in before], [3, 8])
            self.assertEqual(conn.execute(index).fetchone()[0], index_before)
            conn.execute(add, ("monthly",))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(add, ("yearly",))
            conn.execute("DELETE FROM accounts")
            self.assertEqual(conn.execute(rows).fetchall(), [])
        finally:
            conn.close()

    def _board_with_old_reports(self):
        """A board at version 18 with the items migration 19 moves or leaves; ids run against the numbers."""
        root = make_root(self.tmp)
        items = [  # id, number, kind, title, status, priority, parent id, plan task number, labelled
            (20, 1, "bug", "omi-board:  list fails: badly ", "todo", "p1", None, None, True),
            (19, 2, "change", "omi-lint: a clearer line", "done", "p2", None, None, True),
            (18, 3, "chore", "omi-skills: a new skill", "cancelled", "p0", None, None, True),
            (17, 4, "bug", "omi-squad: was run", "todo", "p2", None, None, True),
            (16, 5, "change", "omi-squad: has a child", "todo", "p2", None, None, True),
            (15, 6, "task", "the child", "todo", "p2", 16, None, False),
            (14, 7, "task", "No plugin here", "in_progress", "p3", None, None, True),
            (13, 8, "task", "omi-board: a task of a plan", "todo", "p2", None, 1, True),
            (12, 9, "feature", "omi-board: a plan", "todo", "p2", None, 0, True),
            (11, 10, "bug", "omi-board: not a report", "todo", "p1", None, None, False),
        ]
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:18]):
            conn = open_board(root)
        for id_, number, kind, title, status, priority, parent, task, labelled in sorted(items, reverse=True):
            conn.execute("INSERT INTO items(id, project_id, number, key, kind, title, body, status, priority,"
                         " parent_item_id, plan_path, plan_task_number, created_at, updated_at)"
                         " VALUES (?,1,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (id_, number, f"OMI-{number}", kind, title, f" body {number}\n", status, priority, parent,
                          None if task is None else "docs/plans/p.md", task, f"created {number}", f"updated {number}"))
            conn.execute("INSERT INTO item_labels(item_id, label) VALUES (?, 'other')", (id_,))
            if labelled:
                conn.execute("INSERT INTO item_labels(item_id, label) VALUES (?, 'field-feedback')", (id_,))
            conn.execute("INSERT INTO item_events(item_id, actor, field, new_value) VALUES (?, 'main', 'status', ?)",
                         (id_, status))
        conn.execute("INSERT INTO agent_runs(item_id, slot) VALUES (17, 'eng-1')")
        conn.commit()
        return root, conn

    def test_feedback_migration_moves_the_old_reports(self):
        # Catches: an old report lost, renumbered or changed on its way, an item the squad worked on or planned
        # turned into a report, or the move touching the items it reads.
        root, conn = self._board_with_old_reports()
        columns = _columns(conn, ["items", "item_labels", "item_events", "agent_runs"])
        before = _rows(conn, columns)
        conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([tuple(r) for r in conn.execute(
                "SELECT id, project_id, number, key, kind, plugin, title, body, blocked, status, reason, same_as_id,"
                " former_item_id, created_at, updated_at FROM feedback_reports ORDER BY number")], [
                (1, 1, 1, "FB-1", "bug", "omi-board", "list fails: badly", " body 1\n", 1, "open", None, None, 20,
                 "created 1", "updated 1"),
                (2, 1, 2, "FB-2", "change", "omi-lint", "a clearer line", " body 2\n", 0, "done", None, None, 19,
                 "created 2", "updated 2"),
                (3, 1, 3, "FB-3", "idea", "omi-skills", "a new skill", " body 3\n", 1, "dismissed",
                 "closed before the Feedback section", None, 18, "created 3", "updated 3"),
                (4, 1, 4, "FB-4", "idea", "", "No plugin here", " body 7\n", 0, "open", None, None, 14,
                 "created 7", "updated 7"),
            ])
            self.assertEqual(conn.execute("SELECT count(*) FROM feedback_fixes").fetchone()[0], 0)
            self.assertEqual(_rows(conn, columns), before)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            conn.close()

    def test_feedback_migration_upgrades_a_board_without_reports(self):
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:18]):
            conn = open_board(root)
        _seed_board(conn)
        conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
            self.assertEqual(conn.execute("SELECT count(*) FROM feedback_reports").fetchone()[0], 0)
        finally:
            conn.close()

    def test_feedback_tables_refuse_wrong_rows(self):
        # Catches: a constraint of the two feedback tables missing or too narrow.
        conn = open_board(make_root(self.tmp))

        def add(table, **values):
            conn.execute(f"INSERT INTO {table}({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                         tuple(values.values()))

        def report(number, **values):
            add("feedback_reports", **{"project_id": 1, "number": number, "key": f"FB-{number}", "kind": "bug",
                                       "title": "t", "body": "b", **values})

        def fix(**values):
            add("feedback_fixes", **{"report_id": 1, "item_id": 1, "origin": "plan", **values})

        try:
            for number in (1, 2):
                conn.execute("INSERT INTO items(project_id, number, key, kind, title) VALUES (1, ?, ?, 'task', 'T')",
                             (number, f"OMI-{number}"))
            report(1, former_item_id=1)
            self.assertEqual(tuple(conn.execute("SELECT plugin, blocked, status, reason, same_as_id"
                                                " FROM feedback_reports").fetchone()), ("", 0, "open", None, None))
            report(2, kind="change", status="done", blocked=1)
            report(3, kind="idea", status="dismissed", reason="same as FB-1", same_as_id=1)
            fix()
            fix(item_id=2, origin="hand")
            for error, wrong in [
                ("CHECK", {"kind": "chore"}), ("CHECK", {"status": "planned"}), ("CHECK", {"blocked": 2}),
                ("UNIQUE", {"key": "FB-1"}), ("UNIQUE", {"number": 1}), ("UNIQUE", {"former_item_id": 1}),
                ("FOREIGN KEY", {"project_id": 9}), ("FOREIGN KEY", {"same_as_id": 9}),
                ("FOREIGN KEY", {"former_item_id": 9}),
                *(("NOT NULL", {c: None}) for c in ("project_id", "number", "key", "kind", "plugin", "title", "body",
                                                    "blocked", "status")),
            ]:
                with self.subTest(table="feedback_reports", **wrong), \
                        self.assertRaisesRegex(sqlite3.IntegrityError, error):
                    report(**{"number": 4, "key": "FB-4", **wrong})
            for error, wrong in [
                ("UNIQUE", {"origin": "hand"}), ("CHECK", {"report_id": 2, "origin": "scope"}),
                ("FOREIGN KEY", {"report_id": 9}), ("FOREIGN KEY", {"item_id": 9}),
                *(("NOT NULL", {c: None}) for c in ("report_id", "item_id", "origin")),
            ]:
                with self.subTest(table="feedback_fixes", **wrong), \
                        self.assertRaisesRegex(sqlite3.IntegrityError, error):
                    fix(**wrong)
            self.assertEqual({r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL AND tbl_name LIKE 'feedback_%'")},
                {"feedback_reports_same_as_id", "feedback_fixes_item_id"})
        finally:
            conn.close()

    def _board_at_19(self):
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:19]):
            return root, open_board(root)

    def _full_board_at_19(self):
        """A v19 board with a row in every table the work on items writes; returns its root, columns, rows, indexes."""
        root, conn = self._board_at_19()
        _seed_board(conn)
        for sql in (
            "INSERT INTO items(id, project_id, number, key, kind, title, body, status, priority, level, assignee,"
            " estimate, created_at, updated_at) VALUES"
            " (40, 1, 6, 'OMI-6', 'bug', 'Moved', 'text', 'blocked', 'p1', 'high', 'ann', '2h', 'c6', 'u6'),"
            " (30, 1, 7, 'OMI-7', 'chore', 'Dropped', '', 'cancelled', 'p3', 'low', NULL, NULL, 'c7', 'u7')",
            "INSERT INTO item_events(id, item_id, actor, field, old_value, new_value, created_at) VALUES"
            " (4, 3, 'main', 'status', 'todo', 'in_progress', 'c1'), (9, 30, 'main', 'status', 'todo', 'cancelled', 'c2')",
            "INSERT INTO live_signs(id, item_id, state, signed_at, created_at, updated_at) VALUES"
            " (5, 3, 'working', 's1', 'c3', 'u3'), (8, 2, 'waiting_slot', 's2', 'c4', 'u4')",
            "INSERT INTO feedback_reports(id, project_id, number, key, kind, title, body, former_item_id) VALUES"
            " (3, 1, 1, 'FB-1', 'bug', 'Moved', 'text', 40), (6, 1, 2, 'FB-2', 'idea', 'Fixed', 'text', NULL)",
            "INSERT INTO feedback_fixes(report_id, item_id, origin) VALUES (6, 4, 'plan')",
            "INSERT INTO documents(project_id, path, kind, title) VALUES (1, 'docs/plans/shop.md', 'plan', 'Shop')",
            "INSERT INTO document_versions(document_id, number, sha256, content) VALUES (1, 1, 'abc', 'x')",
            "INSERT INTO plan_reviews(document_id, version_id, round, kind) VALUES (1, 1, 1, 'reviewed')",
            "INSERT INTO plan_review_findings(plan_review_id, number, severity, line_start, text)"
            " VALUES (1, 1, 'risk', 3, 'x')",
        ):
            conn.execute(sql)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"
                                             " AND name <> 'schema_version' AND name NOT LIKE 'sqlite_%'")]
        columns = _columns(conn, tables)
        state = root, columns, _rows(conn, columns), self._indexes(conn, tables)
        conn.close()
        return state

    def _indexes(self, conn, tables):
        return sorted(tuple(r) for r in conn.execute(
            "SELECT tbl_name, name, coalesce(sql, '') FROM sqlite_master WHERE type='index'") if r[0] in tables)

    def test_migration_20_keeps_every_row(self):
        # Catches: the rebuild of items or live_signs losing, renumbering or restamping a row, an index or a key.
        root, columns, before, indexes = self._full_board_at_19()
        for table in ("items", "item_labels", "item_files", "item_dependencies", "agent_runs", "item_events", "findings",
                      "file_locks", "live_signs", "feedback_reports", "feedback_fixes", "plan_review_findings"):
            self.assertTrue(before[table], table)
        conn = open_board(root)
        try:
            self.assertEqual(_rows(conn, columns), before)
            self.assertEqual(self._indexes(conn, columns), indexes)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual({(r["from"], r["table"]) for r in conn.execute("PRAGMA foreign_key_list(items)")},
                             {("project_id", "projects"), ("parent_item_id", "items"), ("milestone_id", "milestones")})
            self.assertEqual([tuple(r) for r in conn.execute("SELECT DISTINCT plan_review, plan_review_findings"
                                                             " FROM items")], [(None, None)])
            self.assertEqual([tuple(r) for r in conn.execute("SELECT done_count, total_count FROM live_signs")],
                             [(None, None)] * 2)
            self.assertEqual(conn.execute("SELECT count(*) FROM deleted_items").fetchone()[0], 0)
        finally:
            conn.close()

    def test_migration_20_that_fails_leaves_the_board_at_19(self):
        # Catches: a part of the migration staying behind when its last statement fails.
        root, columns, before, indexes = self._full_board_at_19()
        broken = [*schema.MIGRATIONS[:19], schema.MIGRATIONS[19] + "\nINSERT INTO no_such_table VALUES (1);"]
        with mock.patch.object(schema, "MIGRATIONS", broken), self.assertRaises(sqlite3.OperationalError):
            open_board(root)
        conn = sqlite3.connect(root / ".omi/board/board.db")
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")], list(range(1, 20)))
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"
                                                 " AND name <> 'schema_version' AND name NOT LIKE 'sqlite_%'")]
            self.assertEqual(sorted(tables), sorted(columns))
            self.assertEqual(_columns(conn, columns), columns)
            self.assertEqual(_rows(conn, columns), before)
            self.assertEqual(self._indexes(conn, columns), indexes)
        finally:
            conn.close()

    def test_migration_20_takes_the_new_values(self):
        # Catches: a new status, column or table missing, or one of their constraints too narrow or too wide.
        conn = open_board(make_root(self.tmp))
        values = {"project_id": 1, "number": 7, "key": "OMI-7", "kind": "task", "title": "T", "reason": "r",
                  "actor": "main", "deleted_at": "d"}

        def delete(**changed):
            row = {**values, **changed}
            conn.execute(f"INSERT INTO deleted_items({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                         tuple(row.values()))

        try:
            conn.execute("INSERT INTO items(project_id, number, key, kind, title, status, plan_review_findings)"
                         " VALUES (1, 1, 'OMI-1', 'feature', 'F', 'in_qc', 2)")
            for state in ("running", "open", "clean", None):
                conn.execute("UPDATE items SET plan_review=?", (state,))
            for column in ("status", "plan_review"):
                with self.subTest(column), self.assertRaisesRegex(sqlite3.IntegrityError, "CHECK"):
                    conn.execute(f"UPDATE items SET {column}='other'")
            conn.execute("INSERT INTO live_signs(item_id, state, signed_at, done_count, total_count)"
                         " VALUES (1, 'working', 's', 14, 36)")
            delete()
            delete(number=8, key="OMI-8", parent_key="OMI-7", runs=2, input_tokens=1, output_tokens=2,
                   cache_read_tokens=3, cache_creation_tokens=4, cost_usd=0.5)
            for error, wrong in [
                ("UNIQUE", {"number": 9}), ("UNIQUE", {"key": "OMI-9"}),
                ("FOREIGN KEY", {"project_id": 9, "number": 9, "key": "OMI-9"}),
                *(("NOT NULL", {"number": 9, "key": "OMI-9", c: None}) for c in values),
            ]:
                with self.subTest(**wrong), self.assertRaisesRegex(sqlite3.IntegrityError, error):
                    delete(**wrong)
        finally:
            conn.close()

    def _statuses_after_20(self, parents, moved=()):
        """Open a v19 board with these parents: name -> (kind, status, has a plan, name of its parent, statuses of its
        children). A child whose (parent, position) is in `moved` became a feedback report. Returns the board, with
        the status and the board's status events of each parent."""
        root, conn = self._board_at_19()
        ids = {}

        def add(kind, title, status, plan, parent):
            number = conn.execute("SELECT count(*) + 1 FROM items").fetchone()[0]
            return conn.execute(
                "INSERT INTO items(project_id, number, key, kind, title, status, plan_path, plan_task_number,"
                " parent_item_id, updated_at) VALUES (1,?,?,?,?,?,?,?,?,'before')",
                (number, f"OMI-{number}", kind, title, status, f"docs/plans/{title}.md" if plan else None,
                 0 if plan else None, parent)).lastrowid

        for name, (kind, status, plan, parent, children) in parents.items():
            ids[name] = add(kind, name, status, plan, None)
            for position, child in enumerate(children):
                child_id = add("task", f"{name} {position}", child, False, ids[name])
                if (name, position) in moved:
                    conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, title, body,"
                                 " former_item_id) VALUES (1, ?, ?, 'bug', 't', 'b', ?)",
                                 (child_id, f"FB-{child_id}", child_id))
        for name, (_, _, _, parent, _) in parents.items():   # last: a parent may come after its child, or be in a circle
            conn.execute("UPDATE items SET parent_item_id=? WHERE id=?", (ids.get(parent), ids[name]))
        conn.close()
        conn = open_board(root)
        try:
            result = {}
            for name, id_ in ids.items():
                status, updated = conn.execute("SELECT status, updated_at FROM items WHERE id=?", (id_,)).fetchone()
                events = [tuple(r) for r in conn.execute(
                    "SELECT actor, field, old_value, new_value FROM item_events WHERE item_id=? ORDER BY id", (id_,))]
                old = parents[name][1]
                self.assertEqual(events, [] if status == old else [("board", "status", old, status)], name)
                self.assertEqual(updated == "before", status == old, name)
                result[name] = status
            self.assertEqual(conn.execute("SELECT count(*) FROM items WHERE kind='task' AND updated_at<>'before'")
                             .fetchone()[0], 0)
            return result
        finally:
            conn.close()

    def test_migration_20_gives_each_parent_the_status_of_its_children(self):
        cases = {  # name: kind, status before, has a plan, children, status after
            "nothing started": ("feature", "in_progress", True, ["todo", "todo", "cancelled"], "todo"),
            "still todo": ("feature", "todo", True, ["todo"], "todo"),
            "one runs": ("feature", "todo", True, ["todo", "in_progress"], "in_progress"),
            "one in review": ("nfr", "todo", True, ["in_review"], "in_progress"),
            "one blocked": ("change", "todo", False, ["blocked"], "in_progress"),
            "one done": ("feature", "todo", False, ["done", "todo"], "in_progress"),
            "was blocked": ("feature", "blocked", True, ["done", "todo"], "in_progress"),
            "plan closed": ("feature", "in_progress", True, ["done", "cancelled"], "in_review"),
            "no plan closed": ("feature", "todo", False, ["done", "done"], "done"),
            "plan cancelled": ("change", "todo", True, ["cancelled", "cancelled"], "done"),
            "no plan cancelled": ("nfr", "todo", False, ["cancelled"], "done"),
            "already done": ("feature", "done", True, ["done", "todo"], "done"),
            "already cancelled": ("feature", "cancelled", True, ["in_progress"], "cancelled"),
            "no child": ("feature", "blocked", True, [], "blocked"),
            "a bug with a task": ("bug", "todo", False, ["done"], "todo"),
        }
        after = self._statuses_after_20({name: (kind, status, plan, None, children)
                                         for name, (kind, status, plan, children, _) in cases.items()})
        self.assertEqual(after, {name: case[-1] for name, case in cases.items()})

    def test_migration_20_gives_an_epic_the_new_status_of_its_features(self):
        # Catches: an epic judged by the status its features had before the migration, or treated as a plan's parent.
        after = self._statuses_after_20({
            "running epic": ("epic", "todo", False, None, []),
            "half done": ("feature", "todo", True, "running epic", ["done", "todo"]),
            "waiting epic": ("epic", "todo", False, None, []),
            "to be checked": ("feature", "todo", True, "waiting epic", ["done"]),
            "closed epic": ("epic", "todo", True, None, []),
            "closed": ("feature", "todo", False, "closed epic", ["done"]),
            "done epic": ("epic", "done", False, None, []),
            "goes on": ("feature", "todo", False, "done epic", ["in_progress"]),
        })
        self.assertEqual(after, {"running epic": "in_progress", "half done": "in_progress",
                                 "waiting epic": "in_progress", "to be checked": "in_review",
                                 "closed epic": "done", "closed": "done",
                                 "done epic": "done", "goes on": "in_progress"})

    def test_migration_20_sets_a_parent_after_every_parent_below_it(self):
        # Catches: an outer parent judged by the status a nested one had before, or logged with a status in between.
        # The ids run down one board and up the next, so neither order of ids gives the right result.
        chains = {
            "epic": ("epic", "todo", False, None, []),
            "feature in epic": ("feature", "todo", False, "epic", []),
            "change in feature": ("change", "todo", False, "feature in epic", ["in_progress"]),
            "feature": ("feature", "todo", False, None, []),
            "change": ("change", "todo", False, "feature", []),
            "nfr": ("nfr", "todo", False, "change", ["in_progress"]),
            "closed feature": ("feature", "todo", False, None, []),
            "closed change": ("change", "todo", False, "closed feature", ["done"]),
        }
        expected = {name: "done" if name.startswith("closed") else "in_progress" for name in chains}
        for order in (list(chains), list(reversed(chains))):
            with self.subTest(first=order[0]), tempfile.TemporaryDirectory() as self.tmp:
                self.assertEqual(self._statuses_after_20({name: chains[name] for name in order}), expected)

    def test_migration_20_leaves_a_task_with_a_bug_under_it(self):
        after = self._statuses_after_20({"task": ("task", "blocked", False, None, []),
                                         "bug": ("bug", "todo", False, "task", [])})
        self.assertEqual(after, {"task": "blocked", "bug": "todo"})

    def test_migration_20_ends_on_parents_in_a_circle(self):
        # Catches: the upgrade running forever, guessing a status in a circle, or giving up on a parent below one.
        after = self._statuses_after_20({
            "one": ("feature", "todo", False, "other", ["in_progress"]),
            "other": ("feature", "todo", False, "one", []),
            "below": ("change", "todo", False, "other", ["in_progress"]),
        })
        self.assertEqual(after, {"one": "todo", "other": "todo", "below": "in_progress"})

    def test_migration_20_leaves_out_a_child_that_was_moved(self):
        # Catches: a parent kept open, or closed, by an item that is a feedback report now.
        after = self._statuses_after_20({
            "epic": ("epic", "todo", False, None, []),
            "the rest is done": ("feature", "todo", False, "epic", ["done", "todo"]),
            "only child": ("feature", "todo", False, None, ["todo"]),
            "only child, closed": ("feature", "todo", False, None, ["done"]),
            "only child, started": ("feature", "in_progress", False, None, ["todo"]),
        }, moved={("only child, started", 0), ("the rest is done", 1), ("only child", 0), ("only child, closed", 0)})
        self.assertEqual(after, {"epic": "done", "the rest is done": "done", "only child": "todo",
                                 "only child, closed": "todo", "only child, started": "in_progress"})

    def test_migration_21_keeps_every_file_locked(self):
        # Catches: an upgrade that loses a file, or marks one run-only so that its lock is gone.
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:20]):
            conn = open_board(root)
            _seed_board(conn)
            conn.execute("INSERT INTO item_files(item_id, path, action, origin) VALUES (3, 'tests/test_x.py', 'test', 'scope')")
            columns = _columns(conn, ["item_files"])
            before = _rows(conn, columns)
            conn.close()
        conn = open_board(root)
        try:
            self.assertEqual(_rows(conn, columns), before)
            self.assertGreater(len(before["item_files"]), 1)
            self.assertEqual({r[0] for r in conn.execute("SELECT run_only FROM item_files")}, {0})
            add = "INSERT INTO item_files(item_id, path, action, run_only) VALUES (3, ?, 'test', ?)"
            conn.execute(add, ("tests/test_y.py", 1))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(add, ("tests/test_z.py", 2))
        finally:
            conn.close()

    def test_migration_22_keeps_every_row_and_id(self):
        # Catches: the items rebuild for the sub-number losing rows, ids, indexes or foreign keys, or a finding
        # stored as an integer losing its sub-number.
        root = make_root(self.tmp)
        tables = ["items", "item_files", "item_dependencies", "file_locks", "plan_review_findings"]
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:21]):
            conn = open_board(root)
            _seed_board(conn)
            conn.execute("INSERT INTO documents(project_id, path, kind, title)"
                         " VALUES (1, 'docs/plans/shop.md', 'plan', 'Shop')")
            conn.execute("INSERT INTO document_versions(document_id, number, sha256, content)"
                         " VALUES (1, 1, 'abc', 'x')")
            conn.execute("INSERT INTO plan_reviews(document_id, version_id, round, kind)"
                         " VALUES (1, 1, 1, 'reviewed')")
            conn.execute("INSERT INTO plan_review_findings(id, plan_review_id, number, severity, line_start,"
                         " task_number, text) VALUES (7, 1, 1, 'risk', 3, 2, 'x')")
            columns = _columns(conn, tables)
            before = _rows(conn, columns)
            indexes = self._indexes(conn, tables)
            conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
            self.assertEqual(_rows(conn, columns), before)
            self.assertEqual(self._indexes(conn, tables), indexes)
            self.assertEqual([r[0] for r in conn.execute("SELECT plan_sub_number FROM items ORDER BY id")], [0] * 5)
            self.assertEqual([r[0] for r in conn.execute("SELECT sub_number FROM plan_review_findings")], [0])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO items(project_id, number, key, kind, title, plan_path,"
                             " plan_task_number, plan_sub_number)"
                             " VALUES (1, 9, 'OMI-9', 'task', 'T', 'docs/plans/shop.md', 2, 0)")
        finally:
            conn.close()

    def test_migration_23_keeps_every_profile(self):
        # Catches: migration 23 losing or rewriting a profile or account, or not adding off_hours null.
        root = make_root(self.tmp)
        tables = ["accounts", "profiles", "settings_events"]
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:22]):
            conn = open_board(root)
            conn.execute("INSERT INTO accounts(id, name, kind, created_at, updated_at)"
                         " VALUES (3, 'sub', 'subscription', 'c1', 'u1')")
            conn.execute("INSERT INTO profiles(id, name, role, harness, model, effort, account_id, level, position,"
                         " enabled, created_at, updated_at) VALUES"
                         " (5, 'p1', 'engineer', 'claudecode', 'sonnet', 'medium', 3, 'medium', 1, 1, 'c2', 'u2'),"
                         " (2, 'p2', 'reviewer', 'claudecode', 'opus', 'high', NULL, 'high', 1, 0, 'c3', 'u3')")
            conn.execute("INSERT INTO settings_events(actor, entity, name, field, old_value, new_value)"
                         " VALUES ('t', 'profile', 'p1', 'enabled', 'False', 'True')")
            columns = _columns(conn, tables)
            before = _rows(conn, columns)
            indexes = self._indexes(conn, tables)
            conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
            self.assertEqual(_rows(conn, columns), before)
            self.assertEqual(self._indexes(conn, tables), indexes)
            self.assertIn("off_hours", _columns(conn, ["profiles"])["profiles"])
            self.assertEqual([r[0] for r in conn.execute("SELECT off_hours FROM profiles ORDER BY id")], [None, None])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            conn.execute("UPDATE profiles SET off_hours='mon-fri 08:00-11:00' WHERE name='p1'")
            self.assertEqual(conn.execute("SELECT off_hours FROM profiles WHERE name='p1'").fetchone()[0],
                             "mon-fri 08:00-11:00")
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


if __name__ == "__main__":
    unittest.main()
