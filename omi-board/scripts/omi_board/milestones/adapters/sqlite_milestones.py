from omi_board.shared.adapters.sqlite.connection import transaction, update_row
from omi_board.shared.domain.errors import BoardError


class SqliteMilestones:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def require(self, name):
        row = self.row_of(name)
        if row is None:
            raise BoardError(f"unknown milestone {name}")
        return row

    def row_of(self, name):
        return self.conn.execute("SELECT * FROM milestones WHERE project_id=1 AND name=?", (name,)).fetchone()

    def exists(self, name):
        return bool(self.conn.execute("SELECT 1 FROM milestones WHERE project_id=1 AND name=?", (name,)).fetchone())

    def insert_milestone(self, name, due_date):
        self.conn.execute("INSERT INTO milestones(project_id, name, due_date) VALUES (1,?,?)", (name, due_date))

    def counts(self, milestone_id):
        done, total = self.conn.execute(
            "SELECT coalesce(sum(status IN ('done','cancelled')), 0), count(*) FROM items WHERE milestone_id=? "
            "AND NOT EXISTS (SELECT 1 FROM feedback_reports r WHERE r.former_item_id=items.id)",
            (milestone_id,)).fetchone()
        return done, total

    def milestone_dict(self, row):
        done, total = self.counts(row["id"])
        return {"name": row["name"], "due_date": row["due_date"], "state": row["state"],
                "open_items": total - done, "done_items": done}

    def all_rows(self):
        return self.conn.execute("SELECT * FROM milestones WHERE project_id=1 ORDER BY id").fetchall()

    def close(self, milestone_id):
        update_row(self.conn, "milestones", milestone_id, state="closed")
