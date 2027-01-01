from omi_board.shared.adapters.sqlite.connection import transaction, update_row
from omi_board.shared.domain.errors import BoardError
from omi_board.shared.domain.task_number import join

from ..domain.catalog import TASK_KINDS


class SqliteItems:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def log_event(self, item_id, actor, field, old, new):
        self.conn.execute(
            "INSERT INTO item_events(item_id, actor, field, old_value, new_value) VALUES (?,?,?,?,?)",
            (item_id, actor, field, old, new),
        )

    def next_number(self):
        # A deleted item's number is never handed out again, so its key and run folder stay its own.
        return self.conn.execute(
            "SELECT coalesce(max(number), 0) + 1 FROM ("
            "SELECT number FROM items WHERE project_id=1"
            " UNION ALL SELECT number FROM deleted_items WHERE project_id=1)"
        ).fetchone()[0]

    def insert_item(self, values):
        columns = ", ".join(values)
        placeholders = ", ".join("?" * len(values))
        cur = self.conn.execute(
            f"INSERT INTO items({columns}) VALUES ({placeholders})", tuple(values.values())
        )
        return cur.lastrowid

    def get_item(self, key):
        row = self.conn.execute("SELECT * FROM items WHERE key=?", (key,)).fetchone()
        if row is None:
            deleted = self.conn.execute("SELECT deleted_at FROM deleted_items WHERE key=?", (key,)).fetchone()
            if deleted is not None:
                raise BoardError(f"unknown item {key} (deleted {deleted[0][:10]})")
            raise BoardError(f"unknown item {key}")
        return row

    def key_of(self, item_id):
        if item_id is None:
            return None
        row = self.conn.execute("SELECT key FROM items WHERE id=?", (item_id,)).fetchone()
        return row[0]

    def milestone_id(self, name):
        row = self.conn.execute(
            "SELECT id FROM milestones WHERE project_id=1 AND name=?", (name,)
        ).fetchone()
        if row is None:
            raise BoardError(f"unknown milestone {name}")
        return row[0]

    def milestone_name(self, item_id):
        if item_id is None:
            return None
        row = self.conn.execute("SELECT name FROM milestones WHERE id=?", (item_id,)).fetchone()
        return row[0]

    def files_of(self, item_id):
        return self.conn.execute(
            "SELECT action, path, run_only FROM item_files WHERE item_id=? ORDER BY id", (item_id,)
        ).fetchall()

    def replace_files(self, item_id, files, run_only=()):
        # A plan re-import replaces the plan's files; files the squad added during a run (`scope`) of an
        # item that is not done stay, so the task keeps what it already changed.
        row = self.conn.execute("SELECT status FROM items WHERE id=?", (item_id,)).fetchone()
        done = row is not None and row[0] in ("done", "cancelled")
        if done:
            self.conn.execute("DELETE FROM item_files WHERE item_id=?", (item_id,))
        else:
            self.conn.execute("DELETE FROM item_files WHERE item_id=? AND origin='plan'", (item_id,))
        scope_paths = set() if done else {r[0] for r in self.conn.execute(
            "SELECT path FROM item_files WHERE item_id=? AND origin='scope'", (item_id,))}
        self.conn.executemany(
            "INSERT INTO item_files(item_id,path,action,origin,run_only) VALUES (?,?,?,'plan',?)",
            [(item_id, path, action, int(path in run_only)) for action, path in files if path not in scope_paths],
        )

    def add_files(self, item_id, paths, origin):
        existing = {r[0] for r in self.conn.execute("SELECT path FROM item_files WHERE item_id=?", (item_id,))}
        added = [path for path in dict.fromkeys(paths) if path not in existing]
        self.conn.executemany(
            "INSERT INTO item_files(item_id,path,action,origin) VALUES (?,?, 'modify', ?)",
            [(item_id, path, origin) for path in added],
        )
        return added

    def child_statuses(self, parent_id):
        return [r[0] for r in self.conn.execute(
            "SELECT status FROM items WHERE parent_item_id=? AND NOT EXISTS "
            "(SELECT 1 FROM feedback_reports r WHERE r.former_item_id=items.id) ORDER BY number", (parent_id,))]

    def has_agent_runs(self, item_id):
        return bool(self.conn.execute("SELECT 1 FROM agent_runs WHERE item_id=?", (item_id,)).fetchone())

    def has_own_runs(self, item_id):
        last = self.conn.execute(
            "SELECT max(created_at) FROM item_events WHERE item_id=? AND field='handed_over'",
            (item_id,)).fetchone()[0]
        if last is None:
            return self.has_agent_runs(item_id)
        return bool(self.conn.execute(
            "SELECT 1 FROM agent_runs WHERE item_id=? AND created_at > ?", (item_id, last)).fetchone())

    def update_item(self, item_id, changes):
        update_row(self.conn, "items", item_id, **changes)

    def dependent_open_keys(self, item_id):
        return [
            row[0]
            for row in self.conn.execute(
                "SELECT i.key FROM item_dependencies d JOIN items i ON i.id=d.item_id "
                "WHERE d.depends_on_item_id=? AND i.status NOT IN ('done','cancelled') "
                "AND NOT EXISTS (SELECT 1 FROM feedback_reports r WHERE r.former_item_id=i.id) "
                "ORDER BY i.number",
                (item_id,),
            )
        ]

    def dependent_keys(self, item_id):
        return [
            row[0]
            for row in self.conn.execute(
                "SELECT i.key FROM item_dependencies d JOIN items i ON i.id=d.item_id "
                "WHERE d.depends_on_item_id=? "
                "AND NOT EXISTS (SELECT 1 FROM feedback_reports r WHERE r.former_item_id=i.id) "
                "ORDER BY i.number",
                (item_id,),
            )
        ]

    def moved_key(self, key):
        row = self.conn.execute(
            "SELECT r.key FROM feedback_reports r JOIN items i ON i.id=r.former_item_id WHERE i.key=?", (key,)
        ).fetchone()
        return None if row is None else row[0]

    def run_totals(self, item_id):
        sums = ", ".join(f"coalesce(sum({c}), 0)" for c in
                         ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens", "cost_usd"))
        return self.conn.execute(
            f"SELECT count(*), {sums} FROM agent_runs WHERE item_id=?", (item_id,)).fetchone()

    def delete_blocker(self, item_id):
        """What stops this item from being deleted: a file lock, a merge queue row, or a live sign
        of the last 90 s (an older one is a dead command's leftover, as the page judges it)."""
        if self.conn.execute("SELECT 1 FROM file_locks WHERE item_id=?", (item_id,)).fetchone():
            return "it holds a file lock"
        if self.queue_state(item_id) is not None:
            return "it is in the merge queue"
        if self.conn.execute(
            "SELECT 1 FROM live_signs WHERE item_id=?"
            " AND signed_at >= strftime('%Y-%m-%dT%H:%M:%fZ','now','-90 seconds')", (item_id,)
        ).fetchone():
            return "a squad command is live on it"
        return None

    def queue_state(self, item_id):
        row = self.conn.execute(
            "SELECT state FROM merge_queue WHERE item_id=?", (item_id,)
        ).fetchone()
        return None if row is None else row[0]

    def delete_queued(self, item_id):
        return bool(self.conn.execute(
            "DELETE FROM merge_queue WHERE item_id=? AND state='queued'", (item_id,)
        ).rowcount)

    def history(self, item_id):
        return self.conn.execute(
            "SELECT * FROM item_events WHERE item_id=? ORDER BY id", (item_id,)
        ).fetchall()

    def list_items(self, **filters):
        where = ["i.project_id=1",
                 "NOT EXISTS (SELECT 1 FROM feedback_reports r WHERE r.former_item_id=i.id)"]
        params = []
        for column, value in (("i.status", filters.get("status")), ("i.stage", filters.get("stage")),
                              ("i.kind", filters.get("kind")), ("i.assignee", filters.get("assignee")),
                              ("i.repo_path", filters.get("repo")), ("m.name", filters.get("milestone"))):
            if value is not None:
                where.append(f"{column}=?")
                params.append(value)
        if filters.get("label") is not None:
            where.append("EXISTS (SELECT 1 FROM item_labels l WHERE l.item_id=i.id AND l.label=?)")
            params.append(filters["label"])
        return self.conn.execute(
            "SELECT i.* FROM items i LEFT JOIN milestones m ON m.id=i.milestone_id WHERE "
            + " AND ".join(where) + " ORDER BY i.number", params
        ).fetchall()

    def readiness_rows(self):
        rows = self.conn.execute(
            "SELECT i.id, i.number, i.key, i.kind, i.status, i.stage, p.key FROM items i "
            "LEFT JOIN items p ON p.id=i.parent_item_id WHERE i.project_id=1 AND NOT EXISTS "
            "(SELECT 1 FROM feedback_reports r WHERE r.former_item_id=i.id) ORDER BY i.number"
        ).fetchall()
        deps = {}
        for item_id, _, dep_key in self.conn.execute(
            "SELECT d.item_id, i.number, i.key FROM item_dependencies d JOIN items i ON i.id=d.depends_on_item_id "
            "WHERE i.project_id=1 AND NOT EXISTS "
            "(SELECT 1 FROM feedback_reports r WHERE r.former_item_id=i.id) ORDER BY i.number"
        ):
            deps.setdefault(item_id, []).append(dep_key)
        return [{"key": key, "number": number, "kind": kind, "status": status, "stage": stage,
                 "parent": parent, "depends_on": deps.get(item_id, [])}
                for item_id, number, key, kind, status, stage, parent in rows]

    def item_dict(self, row, full=False):
        from ..domain.catalog import effective_level
        iid = row["id"]
        data = {
            "key": row["key"], "kind": row["kind"], "title": row["title"],
            "status": row["status"], "stage": row["stage"], "priority": row["priority"],
            "assignee": row["assignee"], "risk": row["risk"], "level": row["level"],
            "effective_level": effective_level(row["level"], row["risk"]), "estimate": row["estimate"],
            "repo": row["repo_path"],
            "plan_task_number": None if row["plan_task_number"] is None
                                else join(row["plan_task_number"], row["plan_sub_number"]),
            "parent": self.key_of(row["parent_item_id"]), "milestone": self.milestone_name(row["milestone_id"]),
            "labels": [r[0] for r in self.conn.execute("SELECT label FROM item_labels WHERE item_id=? ORDER BY label", (iid,))],
            "files": [{"action": r[0], "path": r[1], **({"run_only": True} if r[2] else {})} for r in self.files_of(iid)],
            "depends_on": [r[0] for r in self.conn.execute(
                "SELECT i.key FROM item_dependencies d JOIN items i ON i.id=d.depends_on_item_id"
                " WHERE d.item_id=? AND NOT EXISTS (SELECT 1 FROM feedback_reports r WHERE r.former_item_id=i.id)"
                " ORDER BY i.number", (iid,)
            )],
            "links": [{"kind": r[0], "target": r[1]} for r in self.conn.execute(
                "SELECT kind,target FROM item_links WHERE item_id=? ORDER BY id", (iid,)
            )],
            "has_plan": row["plan_path"] is not None,
            "plan_review": None if row["plan_review"] is None else
                           {"state": row["plan_review"], "findings": row["plan_review_findings"]},
        }
        if row["kind"] in TASK_KINDS:
            data["sub_tasks"] = [r[0] for r in self.conn.execute(
                "SELECT key FROM items WHERE parent_item_id=? AND status!='cancelled' AND NOT EXISTS "
                "(SELECT 1 FROM feedback_reports r WHERE r.former_item_id=items.id)"
                " ORDER BY plan_sub_number=0, plan_sub_number, number", (iid,))]
        if full:
            data["body"] = row["body"]
        return data

    def add_label(self, item_id, label, remove):
        sql = "DELETE FROM item_labels WHERE item_id=? AND label=?" if remove else "INSERT OR IGNORE INTO item_labels(item_id,label) VALUES (?,?)"
        return bool(self.conn.execute(sql, (item_id, label)).rowcount)

    def add_link(self, item_id, kind, target, remove):
        sql = "DELETE FROM item_links WHERE item_id=? AND kind=? AND target=?" if remove else "INSERT OR IGNORE INTO item_links(item_id,kind,target) VALUES (?,?,?)"
        return bool(self.conn.execute(sql, (item_id, kind, target)).rowcount)

    def dependencies(self, item_id):
        return [row[0] for row in self.conn.execute(
            "SELECT depends_on_item_id FROM item_dependencies WHERE item_id=?", (item_id,)
        )]

    def waiting_on(self, item_id, moved=None):
        row = self.conn.execute("SELECT kind, parent_item_id FROM items WHERE id=?", (item_id,)).fetchone()
        child_exclude = None
        parent_id = row["parent_item_id"]
        if moved is not None:
            moved_id, old_id, new_id = moved
            if item_id == old_id:
                child_exclude = moved_id
            if item_id == moved_id:
                parent_id = new_id
        ids = self.dependencies(item_id)
        if row["kind"] in TASK_KINDS:
            sql = ("SELECT id FROM items WHERE parent_item_id=? AND status!='cancelled' AND NOT EXISTS "
                   "(SELECT 1 FROM feedback_reports r WHERE r.former_item_id=items.id)")
            params = [item_id]
            if child_exclude is not None:
                sql += " AND id!=?"
                params.append(child_exclude)
            ids += [r[0] for r in self.conn.execute(sql, params)]
        if parent_id is not None:
            parent = self.conn.execute("SELECT kind FROM items WHERE id=?", (parent_id,)).fetchone()
            if parent["kind"] in TASK_KINDS:
                ids += self.dependencies(parent_id)
        return list(dict.fromkeys(ids))

    def add_dependency(self, item_id, depends_on_id, remove):
        sql = "DELETE FROM item_dependencies WHERE item_id=? AND depends_on_item_id=?" if remove else "INSERT OR IGNORE INTO item_dependencies(item_id,depends_on_item_id) VALUES (?,?)"
        return bool(self.conn.execute(sql, (item_id, depends_on_id)).rowcount)
