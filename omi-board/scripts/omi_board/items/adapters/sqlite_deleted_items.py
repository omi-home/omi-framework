"""The record of deleted items, and the erase that takes every row of the item with it."""
from omi_board.shared.adapters.sqlite.connection import NOW_SQL

_ITEM_TABLES = ("item_labels", "item_files", "item_links", "file_locks", "merge_queue", "agent_runs",
                "item_events", "live_signs")


class SqliteDeletedItems:
    def __init__(self, conn):
        self.conn = conn

    def add(self, row):
        columns = ", ".join(row)
        marks = ", ".join("?" * len(row))
        self.conn.execute(f"INSERT INTO deleted_items({columns}) VALUES ({marks})", tuple(row.values()))

    def get(self, key):
        return self.conn.execute("SELECT * FROM deleted_items WHERE key=?", (key,)).fetchone()

    def list(self):
        return self.conn.execute("SELECT * FROM deleted_items ORDER BY deleted_at DESC, id DESC").fetchall()

    def erase(self, item_id):
        for table in _ITEM_TABLES:
            self.conn.execute(f"DELETE FROM {table} WHERE item_id=?", (item_id,))
        self.conn.execute("DELETE FROM item_dependencies WHERE item_id=? OR depends_on_item_id=?",
                          (item_id, item_id))
        self.conn.execute("DELETE FROM feedback_fixes WHERE item_id=?", (item_id,))
        # A finding stays and loses its link; one the item was planned to fix is open again.
        self.conn.execute(f"UPDATE findings SET status='open', updated_at={NOW_SQL}"
                          " WHERE status='planned' AND fixed_by_item_id=?", (item_id,))
        self.conn.execute(f"UPDATE findings SET found_in_item_id=NULL, updated_at={NOW_SQL}"
                          " WHERE found_in_item_id=?", (item_id,))
        self.conn.execute(f"UPDATE findings SET fixed_by_item_id=NULL, updated_at={NOW_SQL}"
                          " WHERE fixed_by_item_id=?", (item_id,))
        # A child that was moved to Feedback stays an item, out of the deleted parent.
        self.conn.execute(f"UPDATE items SET parent_item_id=NULL, updated_at={NOW_SQL} WHERE parent_item_id=?",
                          (item_id,))
        self.conn.execute("DELETE FROM items WHERE id=?", (item_id,))
