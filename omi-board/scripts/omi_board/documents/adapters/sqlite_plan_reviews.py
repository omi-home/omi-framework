from omi_board.shared.adapters.sqlite.connection import NOW_SQL
from omi_board.shared.domain.task_number import join, order


class SqlitePlanReviews:
    def __init__(self, conn):
        self.conn = conn

    def add(self, document_id, version_id, round, kind, reason, findings: list[dict]) -> int:
        review_id = self.conn.execute(
            "INSERT INTO plan_reviews(document_id, version_id, round, kind, reason) VALUES (?,?,?,?,?)",
            (document_id, version_id, round, kind, reason)).lastrowid
        for number, finding in enumerate(findings, start=1):
            task_number = finding.get("task_number")
            task, sub = order(task_number) if task_number is not None else (None, 0)
            self.conn.execute(
                "INSERT INTO plan_review_findings(plan_review_id, number, severity, line_start, task_number,"
                " sub_number, text) VALUES (?,?,?,?,?,?,?)",
                (review_id, number, finding["severity"], finding["line_start"], task, sub, finding["text"]))
        return review_id

    def latest(self, document_id) -> dict | None:
        row = self.conn.execute(
            "SELECT r.id, r.round, r.kind, r.reason, v.number AS version FROM plan_reviews r"
            " JOIN document_versions v ON v.id=r.version_id WHERE r.document_id=? ORDER BY r.id DESC LIMIT 1",
            (document_id,)).fetchone()
        if row is None:
            return None
        findings = [{"number": f["number"], "severity": f["severity"], "line_start": f["line_start"],
                     "task_number": None if f["task_number"] is None
                                   else join(f["task_number"], f["sub_number"]),
                     "text": f["text"], "answer": f["answer"]}
                    for f in self.conn.execute(
                        "SELECT number, severity, line_start, task_number, sub_number, text, answer"
                        " FROM plan_review_findings WHERE plan_review_id=? ORDER BY number", (row["id"],))]
        return {"id": row["id"], "round": row["round"], "kind": row["kind"], "reason": row["reason"],
                "version": row["version"], "findings": findings}

    def answer(self, review_id, number, answer) -> None:
        self.conn.execute(f"UPDATE plan_review_findings SET answer=?, updated_at={NOW_SQL}"
                          " WHERE plan_review_id=? AND number=?", (answer, review_id, number))
