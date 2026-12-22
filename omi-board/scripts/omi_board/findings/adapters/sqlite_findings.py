from omi_board.shared.adapters.sqlite.connection import transaction, update_row
from omi_board.shared.domain.errors import BoardError


class SqliteFindings:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def require(self, key):
        row = self.conn.execute("SELECT * FROM findings WHERE key=?", (key,)).fetchone()
        if row is None:
            raise BoardError(f"unknown finding {key}")
        return row

    def _item_key(self, item_id):
        return self.conn.execute("SELECT key FROM items WHERE id=?", (item_id,)).fetchone()[0] if item_id else None

    def finding_dict(self, r) -> dict:
        return {"key": r["key"], "status": r["status"], "severity": r["severity"], "repo": r["repo_path"],
                "file": r["file_path"], "line_start": r["line_start"], "line_end": r["line_end"], "text": r["text"],
                "found_in": self._item_key(r["found_in_item_id"]), "fixed_by": self._item_key(r["fixed_by_item_id"]),
                "reason": r["reason"]}

    def next_number(self):
        return self.conn.execute("SELECT coalesce(max(number), 0) + 1 FROM findings").fetchone()[0]

    def insert_finding(self, number, key, found_in_item_id, repo_path, file_path, line_start, line_end, severity, text):
        self.conn.execute("INSERT INTO findings(number, key, found_in_item_id, repo_path, file_path, line_start, line_end,"
                          " severity, text) VALUES (?,?,?,?,?,?,?,?,?)",
                          (number, key, found_in_item_id, repo_path, file_path, line_start, line_end, severity, text))

    def filtered(self, status, repo, file, item_id):
        where, params = [], []
        for column, value in (("status", status), ("repo_path", repo), ("file_path", file)):
            if value is not None:
                where.append(f"{column}=?"); params.append(value)
        if item_id is not None:
            where.append("(found_in_item_id=? OR fixed_by_item_id=?)"); params += [item_id, item_id]
        sql = "SELECT * FROM findings" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY number"
        return self.conn.execute(sql, params).fetchall()

    def matched(self, item_id, repo_path):
        return self.conn.execute(
            "SELECT f.* FROM findings f JOIN item_files x ON x.item_id=? AND x.path=f.file_path"
            " WHERE f.status='open' AND f.severity='nit' AND coalesce(f.repo_path,'')=?"
            " AND f.text NOT LIKE '%outside Files:%'"
            " ORDER BY f.number", (item_id, repo_path or "")).fetchall()

    def item_files(self, item_id):
        return [r[0] for r in self.conn.execute("SELECT path FROM item_files WHERE item_id=? ORDER BY id", (item_id,))]

    def planned_for_item(self, item_id):
        return self.conn.execute("SELECT * FROM findings WHERE status='planned' AND fixed_by_item_id=? ORDER BY number",
                                 (item_id,)).fetchall()

    def set_status(self, finding_id, status, **fields):
        update_row(self.conn, "findings", finding_id, status=status, **fields)

    def clear_fixed_by(self, finding_id):
        update_row(self.conn, "findings", finding_id, fixed_by_item_id=None)

    def append_outside(self, finding_id, path):
        row = self.conn.execute("SELECT text FROM findings WHERE id=?", (finding_id,)).fetchone()
        if row is not None and "outside Files:" not in row[0]:
            update_row(self.conn, "findings", finding_id, text=f"{row[0]} outside Files: {path}")
