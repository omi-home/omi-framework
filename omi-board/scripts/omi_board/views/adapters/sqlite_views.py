class SqliteViews:
    def __init__(self, conn):
        self.conn = conn

    def stage_events(self):
        stage_events = {}
        for e in self.conn.execute("SELECT * FROM item_events WHERE field='stage' ORDER BY id"):
            stage_events.setdefault(e["item_id"], []).append(e)
        return stage_events

    def recent_events(self, limit):
        return [{"key": r["key"], "at": r["created_at"], "actor": r["actor"], "field": r["field"],
                 "old": r["old_value"], "new": r["new_value"]}
                for r in self.conn.execute("SELECT e.*, i.key FROM item_events e JOIN items i ON i.id=e.item_id"
                                           " ORDER BY e.id DESC LIMIT ?", (limit,))]

    def today_cost_usd(self, day):
        return self.conn.execute("SELECT coalesce(sum(cost_usd), 0) FROM agent_runs WHERE substr(CASE WHEN outcome='running' THEN created_at ELSE updated_at END, 1, 10)=?",
                                 (day,)).fetchone()[0]

    def project_name(self):
        project = self.conn.execute("SELECT name FROM projects WHERE id=1").fetchone()
        return project["name"] if project else ""

    def open_findings_count(self, item_id, key=None):
        # `key` only mirrors the use-case call shape; the count is by item id, as today's query.
        return self.conn.execute("SELECT count(*) FROM findings WHERE found_in_item_id=? AND status='open'",
                                 (item_id,)).fetchone()[0]

    def finding_created_at(self):
        return {r["key"]: r["created_at"] for r in self.conn.execute("SELECT key, created_at FROM findings")}

    def document_status(self, path):
        row = self.conn.execute("SELECT status FROM documents WHERE path=?", (path,)).fetchone()
        return row["status"] if row else None
