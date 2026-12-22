from omi_board.plans.domain.plan_parser import PLAN_LINK_KINDS
from omi_board.shared.adapters.sqlite.connection import transaction, update_row


class SqlitePlans:
    """The plan columns (plan_path, plan_task_number) of items, and the plan-owned links and dependencies."""

    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def task_item(self, plan_rel, number):
        return self.conn.execute("SELECT key, kind, repo_path AS repo FROM items WHERE plan_path=? AND plan_task_number=?",
                                 (plan_rel, number)).fetchone()

    def mark_plan_task(self, item_id, plan_rel, number):
        update_row(self.conn, "items", item_id, plan_path=plan_rel, plan_task_number=number)

    def set_kind(self, item_id, kind):
        update_row(self.conn, "items", item_id, kind=kind)

    def plan_links(self, item_id):
        return {(r["kind"], r["target"]) for r in self.conn.execute(
            f"SELECT kind, target FROM item_links WHERE item_id=? AND kind IN ({','.join('?' * len(PLAN_LINK_KINDS))})",
            (item_id, *PLAN_LINK_KINDS))}

    def plan_tasks(self, plan_rel):
        return self.conn.execute(
            "SELECT id, plan_task_number, key, title, status, stage FROM items WHERE plan_path=? AND plan_task_number > 0",
            (plan_rel,)).fetchall()

    def dependencies_among(self, item_ids):
        marks = ",".join("?" * len(item_ids))
        return [(r[0], r[1]) for r in self.conn.execute(
            f"SELECT item_id, depends_on_item_id FROM item_dependencies"
            f" WHERE item_id IN ({marks}) AND depends_on_item_id IN ({marks})", (*item_ids, *item_ids))]

    def has_items(self) -> bool:
        return self.conn.execute("SELECT 1 FROM items LIMIT 1").fetchone() is not None

    def closed_tasks(self, plan_rel):
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT plan_task_number, status FROM items WHERE plan_path=? AND status IN ('done','cancelled')",
            (plan_rel,))}
