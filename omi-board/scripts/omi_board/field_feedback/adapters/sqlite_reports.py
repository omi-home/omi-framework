from omi_board.field_feedback.domain.report_status import report_status
from omi_board.shared.adapters.sqlite.connection import transaction, update_row
from omi_board.shared.domain.errors import BoardError


class SqliteReports:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def require(self, key):
        row = self.conn.execute("SELECT * FROM feedback_reports WHERE key=?", (key,)).fetchone()
        if row is None:
            raise BoardError(f"unknown feedback {key}")
        return row

    def key_of(self, table, row_id):
        return self.conn.execute(f"SELECT key FROM {table} WHERE id=?", (row_id,)).fetchone()[0] if row_id else None

    def add(self, kind, plugin, title, body, blocked):
        number = self.conn.execute(
            "SELECT coalesce(max(number), 0) + 1 FROM feedback_reports WHERE project_id=1").fetchone()[0]
        key = f"FB-{number}"
        self.conn.execute(
            "INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body, blocked)"
            " VALUES (1,?,?,?,?,?,?,?)",
            (number, key, kind, plugin, title, body, int(bool(blocked))))
        return key

    def update(self, key, **fields):
        update_row(self.conn, "feedback_reports", self.require(key)["id"], **fields)

    def _fixes(self):
        rows = self.conn.execute(
            "SELECT f.report_id, i.key, i.status FROM feedback_fixes f JOIN items i ON i.id=f.item_id"
            " ORDER BY i.number, i.id").fetchall()
        fixes, statuses = {}, {}
        for r in rows:
            fixes.setdefault(r["report_id"], []).append(r["key"])
            statuses.setdefault(r["report_id"], []).append(r["status"])
        return fixes, statuses

    def report_dict(self, r, fixes=None, statuses=None):
        return {"key": r["key"], "kind": r["kind"],
                "status": report_status(r["status"], (statuses or {}).get(r["id"], [])),
                "plugin": r["plugin"], "title": r["title"], "body": r["body"], "blocked": bool(r["blocked"]),
                "reason": r["reason"], "same_as": self.key_of("feedback_reports", r["same_as_id"]),
                "former_item": self.key_of("items", r["former_item_id"]),
                "fixes": (fixes or {}).get(r["id"], []), "created_at": r["created_at"]}

    def get(self, key):
        r = self.require(key)
        rows = self.conn.execute(
            "SELECT i.key, i.status FROM feedback_fixes f JOIN items i ON i.id=f.item_id"
            " WHERE f.report_id=? ORDER BY i.number, i.id", (r["id"],)).fetchall()
        return self.report_dict(r, {r["id"]: [x["key"] for x in rows]},
                                {r["id"]: [x["status"] for x in rows]})

    def list(self):
        fixes, statuses = self._fixes()
        return [self.report_dict(r, fixes, statuses)
                for r in self.conn.execute("SELECT * FROM feedback_reports ORDER BY number, id").fetchall()]
