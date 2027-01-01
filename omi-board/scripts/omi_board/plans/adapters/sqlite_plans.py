from omi_board.plans.domain.plan_parser import PLAN_LINK_KINDS
from omi_board.shared.adapters.sqlite.connection import transaction, update_row
from omi_board.shared.domain.task_number import join, order


class SqlitePlans:
    """The plan columns (plan_path, plan_task_number, plan_sub_number) of items, and the plan-owned links and dependencies."""

    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def task_item(self, plan_rel, number):
        task, sub = order(number)
        return self.conn.execute(
            "SELECT key, kind, repo_path AS repo FROM items"
            " WHERE plan_path=? AND plan_task_number=? AND plan_sub_number=?",
            (plan_rel, task, sub)).fetchone()

    def mark_plan_task(self, item_id, plan_rel, number):
        task, sub = order(number)
        update_row(self.conn, "items", item_id, plan_path=plan_rel, plan_task_number=task, plan_sub_number=sub)

    def set_kind(self, item_id, kind):
        update_row(self.conn, "items", item_id, kind=kind)

    def plan_links(self, item_id):
        return {(r["kind"], r["target"]) for r in self.conn.execute(
            f"SELECT kind, target FROM item_links WHERE item_id=? AND kind IN ({','.join('?' * len(PLAN_LINK_KINDS))})",
            (item_id, *PLAN_LINK_KINDS))}

    def plan_tasks(self, plan_rel):
        return [{"id": r["id"], "plan_task_number": join(r["plan_task_number"], r["plan_sub_number"]),
                 "key": r["key"], "title": r["title"], "status": r["status"]}
                for r in self.conn.execute(
                    "SELECT id, plan_task_number, plan_sub_number, key, title, status FROM items"
                    " WHERE plan_path=? AND plan_task_number > 0", (plan_rel,))]

    def dependencies_among(self, item_ids):
        marks = ",".join("?" * len(item_ids))
        return [(r[0], r[1]) for r in self.conn.execute(
            f"SELECT item_id, depends_on_item_id FROM item_dependencies"
            f" WHERE item_id IN ({marks}) AND depends_on_item_id IN ({marks})", (*item_ids, *item_ids))]

    def has_items(self) -> bool:
        return self.conn.execute("SELECT 1 FROM items LIMIT 1").fetchone() is not None

    def closed_tasks(self, plan_rel):
        return {join(r[0], r[1]): r[2] for r in self.conn.execute(
            "SELECT plan_task_number, plan_sub_number, status FROM items"
            " WHERE plan_path=? AND status IN ('done','cancelled')", (plan_rel,))}
