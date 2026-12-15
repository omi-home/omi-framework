from pathlib import Path

from omi_board.shared.adapters.sqlite.connection import NOW_SQL, transaction, update_row
from omi_board.shared.domain.errors import BoardError

PROJECT_ID = 1


class SqliteDocuments:
    def __init__(self, conn, root=None):
        self.conn = conn
        self.root = Path(root) if root is not None else self._root_of()

    def _root_of(self) -> Path | None:
        """Workspace root from the board file `<root>/.omi/board/board.db` (None for an in-memory board)."""
        file = next((r[2] for r in self.conn.execute("PRAGMA database_list") if r[1] == "main"), "")
        return Path(file).parents[2] if file else None

    def transaction(self):
        return transaction(self.conn)

    def known_paths(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT path FROM documents WHERE project_id=? ORDER BY path", (PROJECT_ID,))]

    def require(self, rel: str):
        from ..domain.doc_paths import norm
        return self.conn.execute("SELECT * FROM documents WHERE project_id=? AND (path=? OR (? AND id=?))",
                                 (PROJECT_ID, norm(rel), str(rel).isdigit(), int(rel) if str(rel).isdigit() else 0)).fetchone()

    def require_by_id(self, doc_id: int):
        return self.conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()

    def require_or_raise(self, rel: str):
        row = self.require(rel)
        if row is None:
            raise BoardError(f"no document {rel}")
        return row

    def require_row_or_raise(self, ref: str):
        ref = str(ref)
        row = self.conn.execute("SELECT * FROM documents WHERE project_id=? AND (path=? OR (? AND id=?))",
                                (PROJECT_ID, ref.rstrip("/"), ref.isdigit(), int(ref) if ref.isdigit() else 0)).fetchone()
        if row is None:
            raise BoardError(f"no document {ref}")
        return row

    def insert_document(self, rel: str, kind: str, title: str) -> int:
        return self.conn.execute("INSERT INTO documents(project_id, path, kind, title) VALUES (?,?,?,?)",
                                 (PROJECT_ID, rel, kind, title)).lastrowid

    def add_version(self, doc_id: int, content: str, sha: str) -> int:
        number = self.conn.execute("SELECT coalesce(max(number), 0) + 1 FROM document_versions WHERE document_id=?",
                                   (doc_id,)).fetchone()[0]
        return self.conn.execute("INSERT INTO document_versions(document_id, number, sha256, content) VALUES (?,?,?,?)",
                                 (doc_id, number, sha, content)).lastrowid

    def latest_sha(self, doc_id: int):
        row = self.conn.execute("SELECT sha256 FROM document_versions WHERE document_id=? ORDER BY number DESC LIMIT 1",
                                (doc_id,)).fetchone()
        return row[0] if row else None

    def latest_version(self, doc_id: int):
        row = self.conn.execute("SELECT id FROM document_versions WHERE document_id=? ORDER BY number DESC LIMIT 1",
                                (doc_id,)).fetchone()
        return row if row else (None,)

    def version_content(self, doc_id: int, number: int):
        row = self.conn.execute("SELECT content FROM document_versions WHERE document_id=? AND number=?",
                                (doc_id, number)).fetchone()
        return row[0] if row else None

    def version_number(self, version_id: int):
        row = self.conn.execute("SELECT number FROM document_versions WHERE id=?", (version_id,)).fetchone()
        return row[0] if row else None

    def version_numbers(self, doc_id: int) -> list[int]:
        return [r[0] for r in self.conn.execute(
            "SELECT number FROM document_versions WHERE document_id=? ORDER BY number", (doc_id,)).fetchall()]

    def version_shas(self, doc_id: int) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT sha256 FROM document_versions WHERE document_id=? ORDER BY number", (doc_id,)).fetchall()]

    def path_of(self, doc_id: int):
        row = self.conn.execute("SELECT path FROM documents WHERE id=?", (doc_id,)).fetchone()
        return row[0] if row else None

    def doc_dict(self, row, root=None) -> dict:
        if root is None:
            root = self.root
        latest = self.conn.execute("SELECT max(number) FROM document_versions WHERE document_id=?", (row["id"],)).fetchone()[0]
        latest_sha = self.conn.execute("SELECT sha256 FROM document_versions WHERE document_id=? AND number=?",
                                       (row["id"], latest)).fetchone()[0]
        approved = self.conn.execute("SELECT number, sha256 FROM document_versions WHERE id=?",
                                     (row["approved_version_id"],)).fetchone() if row["approved_version_id"] else None
        superseded_by = self.conn.execute("SELECT path FROM documents WHERE id=?",
                                          (row["superseded_by_id"],)).fetchone() if row["superseded_by_id"] else None
        approved_number = approved[0] if approved else None
        missing = False
        if root is not None:
            path = Path(root) / row["path"]
            missing = not (path.is_dir() if row["kind"] == "design" else path.is_file())
        return {"id": row["id"], "path": row["path"], "kind": row["kind"], "title": row["title"], "status": row["status"],
                "latest": latest, "approved_number": approved_number,
                "changed_since_approval": approved is not None and approved[1] != latest_sha,
                "missing": missing,
                "approved_by": row["approved_by"], "approved_at": row["approved_at"],
                "superseded_by": superseded_by[0] if superseded_by else None,
                "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def update_title(self, doc_id: int, title: str) -> None:
        update_row(self.conn, "documents", doc_id, title=title)

    def approve_legacy(self, doc_id: int, version_id: int) -> None:
        self.conn.execute(f"UPDATE documents SET status='approved', approved_version_id=?, approved_by='legacy', "
                          f"approved_at={NOW_SQL} WHERE id=?", (version_id, doc_id))

    def set_approved(self, doc_id: int, version_id: int, by: str) -> None:
        update_row(self.conn, "documents", doc_id, status="approved", approved_version_id=version_id,
                   approved_by=by, approved_at=self.conn.execute(f"SELECT {NOW_SQL}").fetchone()[0],
                   superseded_by_id=None)

    def full_dict(self, row) -> dict:
        data = self.doc_dict(row)
        data["content"] = self.version_content(row["id"], data["latest"])
        return data

    def set_superseded(self, doc_id: int, by_id: int) -> None:
        update_row(self.conn, "documents", doc_id, status="superseded", superseded_by_id=by_id)

    def filtered(self, kind, status):
        sql, args = "SELECT * FROM documents WHERE project_id=?", [PROJECT_ID]
        if kind:
            sql, args = sql + " AND kind=?", args + [kind]
        if status:
            sql, args = sql + " AND status=?", args + [status]
        return self.conn.execute(sql + " ORDER BY kind, path", args).fetchall()
