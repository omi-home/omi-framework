from omi_board.field_feedback.domain.report_status import report_status
from omi_board.shared.adapters.sqlite.connection import update_row
from omi_board.shared.domain.errors import BoardError

_SELECT = ("SELECT r.*, sa.key AS same_as_key, fi.key AS former_item_key FROM feedback_reports r"
           " LEFT JOIN feedback_reports sa ON sa.id=r.same_as_id"
           " LEFT JOIN items fi ON fi.id=r.former_item_id")


class SqliteReports:
    def __init__(self, conn):
        self.conn = conn

    def require(self, key):
        row = self.conn.execute(_SELECT + " WHERE r.key=?", (key,)).fetchone()
        if row is None:
            raise BoardError(f"unknown feedback {key}")
        return row

    def status_of(self, key):
        try:
            return self.get(key)["status"]
        except BoardError:
            return None

    def same_as_of(self, key):
        try:
            return self.get(key)["same_as"]
        except BoardError:
            return None

    def _next(self):
        number = self.conn.execute(
            "SELECT coalesce(max(number), 0) + 1 FROM feedback_reports WHERE project_id=1").fetchone()[0]
        return number, f"FB-{number}"

    def add(self, kind, plugin, title, body, blocked):
        number, key = self._next()
        self.conn.execute(
            "INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body, blocked)"
            " VALUES (1,?,?,?,?,?,?,?)",
            (number, key, kind, plugin, title, body, int(bool(blocked))))
        return key

    def adopt(self, item, *, kind, plugin, title, blocked, status, reason):
        number, key = self._next()
        self.conn.execute(
            "INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body, blocked, status,"
            " reason, former_item_id, created_at, updated_at) VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?)",
            (number, key, kind, plugin, title, item["body"], int(bool(blocked)), status, reason, item["id"],
             item["created_at"], item["updated_at"]))
        return key

    def former_of(self, item_id):
        row = self.conn.execute("SELECT key FROM feedback_reports WHERE former_item_id=?", (item_id,)).fetchone()
        return None if row is None else row[0]

    def moved_key(self, item_key):
        row = self.conn.execute("SELECT r.key FROM feedback_reports r JOIN items i ON i.id=r.former_item_id"
                                " WHERE i.key=?", (item_key,)).fetchone()
        return None if row is None else row[0]

    def fixes_of(self, item_id):
        return [r[0] for r in self.conn.execute(
            "SELECT r.key FROM feedback_fixes f JOIN feedback_reports r ON r.id=f.report_id"
            " WHERE f.item_id=? ORDER BY r.number, r.id", (item_id,))]

    def item_status(self, item_key):
        row = self.conn.execute("SELECT status FROM items WHERE key=?", (item_key,)).fetchone()
        if row is None:
            raise BoardError(f"unknown item {item_key}")
        return row["status"]

    def add_fix(self, key, item_key, origin):
        report = self.require(key)
        item = self.conn.execute("SELECT id FROM items WHERE key=?", (item_key,)).fetchone()
        if item is None:
            raise BoardError(f"unknown item {item_key}")
        self.conn.execute("INSERT OR IGNORE INTO feedback_fixes(report_id, item_id, origin) VALUES (?,?,?)",
                          (report["id"], item["id"], origin))

    def add_fixes_of(self, source_key, target_key):
        source, target = self.require(source_key), self.require(target_key)
        self.conn.execute(
            "INSERT OR IGNORE INTO feedback_fixes(report_id, item_id, origin)"
            " SELECT ?, item_id, origin FROM feedback_fixes WHERE report_id=?",
            (target["id"], source["id"]))

    def set_plan_fixes(self, item_key, keys):
        item = self.conn.execute("SELECT id FROM items WHERE key=?", (item_key,)).fetchone()
        if item is None:
            raise BoardError(f"unknown item {item_key}")
        wanted = {self.require(key)["id"] for key in keys}
        current = {r[0] for r in self.conn.execute(
            "SELECT report_id FROM feedback_fixes WHERE item_id=? AND origin='plan'", (item["id"],))}
        changed = False
        for report_id in sorted(current - wanted):
            self.conn.execute("DELETE FROM feedback_fixes WHERE report_id=? AND item_id=? AND origin='plan'",
                              (report_id, item["id"]))
            changed = True
        for report_id in sorted(wanted - current):
            cur = self.conn.execute("INSERT OR IGNORE INTO feedback_fixes(report_id, item_id, origin)"
                                    " VALUES (?,?, 'plan')", (report_id, item["id"]))
            changed |= cur.rowcount > 0
        return changed

    def update(self, key, **fields):
        if "same_as" in fields:
            same_as = fields.pop("same_as")
            fields["same_as_id"] = self.require(same_as)["id"] if same_as is not None else None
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

    def report_dict(self, r, fixes, statuses):
        return {"key": r["key"], "kind": r["kind"],
                "status": report_status(r["status"], statuses.get(r["id"], [])),
                "plugin": r["plugin"], "title": r["title"], "body": r["body"], "blocked": bool(r["blocked"]),
                "reason": r["reason"], "same_as": r["same_as_key"], "former_item": r["former_item_key"],
                "fixes": fixes.get(r["id"], []), "created_at": r["created_at"]}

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
                for r in self.conn.execute(_SELECT + " ORDER BY r.number, r.id").fetchall()]
