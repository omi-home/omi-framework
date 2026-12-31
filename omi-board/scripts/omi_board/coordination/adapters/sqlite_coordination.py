from omi_board.shared.adapters.sqlite.connection import transaction, update_row


class SqliteCoordination:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def items_files_of(self, item_id):
        """The files the item edits: a test it only runs is not locked."""
        return [r[0] for r in self.conn.execute(
            "SELECT path FROM item_files WHERE item_id=? AND run_only=0 ORDER BY id", (item_id,))]

    def lock_holder(self, repo_path, path, exclude_item_id):
        row = self.conn.execute("SELECT i.key FROM file_locks l JOIN items i ON i.id=l.item_id"
                                " WHERE l.repo_path=? AND l.path=? AND l.item_id<>?", (repo_path, path, exclude_item_id)).fetchone()
        return None if row is None else row[0]

    def insert_lock(self, item_id, repo_path, path):
        return bool(self.conn.execute("INSERT OR IGNORE INTO file_locks(item_id, repo_path, path) VALUES (?,?,?)",
                                      (item_id, repo_path, path)).rowcount)

    def locked_paths(self, item_id):
        return [r[0] for r in self.conn.execute("SELECT path FROM file_locks WHERE item_id=? ORDER BY id", (item_id,))]

    def delete_locks(self, item_id):
        return self.conn.execute("DELETE FROM file_locks WHERE item_id=?", (item_id,)).rowcount

    def all_locks(self):
        return [{"repo": r[0], "path": r[1], "key": r[2]} for r in self.conn.execute(
            "SELECT l.repo_path, l.path, i.key FROM file_locks l JOIN items i ON i.id=l.item_id ORDER BY l.repo_path, l.path")]

    def queued_row(self, item_id):
        return self.conn.execute("SELECT * FROM merge_queue WHERE item_id=?", (item_id,)).fetchone()

    def insert_queue(self, item_id):
        self.conn.execute("INSERT INTO merge_queue(item_id) VALUES (?)", (item_id,))

    def merging_exists(self):
        return bool(self.conn.execute("SELECT 1 FROM merge_queue WHERE state='merging'").fetchone())

    def oldest_queued(self):
        return self.conn.execute("SELECT q.id, q.item_id, i.key FROM merge_queue q JOIN items i ON i.id=q.item_id"
                                 " WHERE q.state='queued' ORDER BY q.id LIMIT 1").fetchone()

    def set_queue_state(self, queue_id, state):
        update_row(self.conn, "merge_queue", queue_id, state=state)

    def delete_queue(self, queue_id):
        return self.conn.execute("DELETE FROM merge_queue WHERE id=?", (queue_id,)).rowcount

    def queue_list(self):
        rows = self.conn.execute("SELECT i.key, q.state FROM merge_queue q JOIN items i ON i.id=q.item_id ORDER BY q.id")
        return [{"position": n, "key": r[0], "state": r[1]} for n, r in enumerate(rows, start=1)]

    def upsert_live_sign(self, item_id, state, signed_at, done=None, total=None):
        self.conn.execute(
            "INSERT INTO live_signs(item_id, state, signed_at, done_count, total_count) VALUES (?,?,?,?,?)"
            " ON CONFLICT(item_id) DO UPDATE SET state=excluded.state, signed_at=excluded.signed_at,"
            " done_count=excluded.done_count, total_count=excluded.total_count,"
            " updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",
            (item_id, state, signed_at, done, total))

    def delete_live_sign(self, item_id):
        return self.conn.execute("DELETE FROM live_signs WHERE item_id=?", (item_id,)).rowcount

    def live_signs(self):
        return [{"key": r[0], "state": r[1], "at": r[2], "done": r[3], "total": r[4]}
                for r in self.conn.execute(
                    "SELECT i.key, s.state, s.signed_at, s.done_count, s.total_count"
                    " FROM live_signs s JOIN items i ON i.id=s.item_id ORDER BY s.id")]
