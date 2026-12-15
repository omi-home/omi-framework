"""Specs, plans and designs of the workspace as board documents. The files in docs/ stay the source: the board only
snapshots them (a new version only when the sha256 changes) and keeps the approval state. It never writes them."""
import difflib
import hashlib
from pathlib import Path

from .shared.adapters.sqlite.connection import NOW_SQL, update_row
from .shared.domain.errors import BoardError

FOLDERS = {"docs/specs": "spec", "docs/plans": "plan", "docs/design": "design"}
TEXT_SUFFIXES = {".md", ".html", ".css", ".js", ".txt"}
MAX_FILE_BYTES = 512 * 1024
LEGACY_MARKER = "approved"   # design folders approved before 0.3.0 hold this file
PROJECT_ID = 1


def _norm(rel: str) -> str:
    """Workspace-relative POSIX path without a trailing slash; an empty, "." or ".." part is refused."""
    rel = str(rel).rstrip("/")
    if any(part in ("", ".", "..") for part in rel.split("/")):
        raise BoardError(f"{rel or '(empty)'}: a document path has no empty, '.' or '..' part")
    return rel


def _kind(rel: str) -> str:
    parts = rel.split("/")
    if len(parts) == 3 and parts[:2] == ["docs", "design"]:
        return "design"
    if len(parts) == 3 and rel.endswith(".md") and "/".join(parts[:2]) in ("docs/specs", "docs/plans"):
        return FOLDERS["/".join(parts[:2])]
    raise BoardError(f"{rel} is not a docs/specs/*.md, docs/plans/*.md or docs/design/<feature> path")


def _title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            for suffix in (" Implementation Plan", " Plan"):
                if title.endswith(suffix):
                    return title[: -len(suffix)].strip()
            return title
    return fallback


def _lf(text: str) -> str:
    """CRLF and lone CR to LF, so the sha256, content and diff match on Windows, Linux and git autocrlf."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _design_content(folder: Path) -> str:
    parts = []
    for path in sorted((p for p in folder.rglob("*") if p.is_file()), key=lambda p: p.relative_to(folder).as_posix()):
        name = path.relative_to(folder).as_posix()
        if name == LEGACY_MARKER:
            continue
        text = None
        if path.suffix.lower() in TEXT_SUFFIXES and path.stat().st_size <= MAX_FILE_BYTES:
            try:
                text = _lf(path.read_bytes().decode("utf-8"))
            except UnicodeDecodeError:
                pass
        parts.append(f"--- {name} (not stored)" if text is None else f"--- {name}\n{text}")
    return "\n".join(parts)


def snapshot(root: Path, rel: str) -> tuple[str, str, str] | None:
    """(kind, title, content) of a workspace-relative spec/plan file or design folder; None when it is gone."""
    rel = _norm(rel)
    kind, path = _kind(rel), Path(root) / rel
    if kind == "design":
        return (kind, path.name, _design_content(path)) if path.is_dir() else None
    if not path.is_file():
        return None
    text = _lf(path.read_bytes().decode("utf-8", errors="replace"))
    return kind, _title(text, path.stem), text


def _scan(root: Path) -> list[str]:
    found = []
    for folder, kind in FOLDERS.items():
        base = Path(root) / folder
        if not base.is_dir():
            continue
        if kind == "design":
            found += [f"{folder}/{p.name}" for p in base.iterdir() if p.is_dir()]
        else:
            found += [f"{folder}/{p.name}" for p in base.glob("*.md") if p.is_file()]
    return sorted(found)


def _add_version(conn, doc_id: int, content: str, sha: str) -> int:
    number = conn.execute("SELECT coalesce(max(number), 0) + 1 FROM document_versions WHERE document_id=?",
                          (doc_id,)).fetchone()[0]
    return conn.execute("INSERT INTO document_versions(document_id, number, sha256, content) VALUES (?,?,?,?)",
                        (doc_id, number, sha, content)).lastrowid


def sync(conn, root: Path, paths: list[str] | None = None, actor="main") -> dict:
    """Snapshot the given paths (default: every spec, plan and design folder plus the known documents).
    New → document + version 1; sha256 changed → next version; unchanged → nothing; gone → kept, listed missing."""
    # shortcut: actor is not recorded yet (no document history table); kept for the CLI's common signature.
    root = Path(root)
    known = [r[0] for r in conn.execute("SELECT path FROM documents WHERE project_id=? ORDER BY path", (PROJECT_ID,))]
    rels = sorted({*_scan(root), *known}) if paths is None else list(dict.fromkeys(_norm(p) for p in paths))
    result = {"added": [], "versioned": [], "missing": []}
    for rel in rels:
        snap = snapshot(root, rel)
        if snap is None:
            result["missing"].append(rel)
            continue
        kind, title, content = snap
        sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        row = conn.execute("SELECT id FROM documents WHERE project_id=? AND path=?", (PROJECT_ID, rel)).fetchone()
        if row is None:
            doc_id = conn.execute("INSERT INTO documents(project_id, path, kind, title) VALUES (?,?,?,?)",
                                  (PROJECT_ID, rel, kind, title)).lastrowid
            version_id = _add_version(conn, doc_id, content, sha)
            if kind == "design" and (root / rel / LEGACY_MARKER).is_file():
                conn.execute(f"UPDATE documents SET status='approved', approved_version_id=?, approved_by='legacy', "
                             f"approved_at={NOW_SQL} WHERE id=?", (version_id, doc_id))
            result["added"].append(rel)
            continue
        latest = conn.execute("SELECT sha256 FROM document_versions WHERE document_id=? ORDER BY number DESC LIMIT 1",
                              (row["id"],)).fetchone()
        if latest["sha256"] == sha:
            continue
        _add_version(conn, row["id"], content, sha)   # append-only: v3 may repeat v1
        update_row(conn, "documents", row["id"], title=title)
        result["versioned"].append(rel)
    return result


def _exists(root: Path, rel: str, kind: str) -> bool:
    path = Path(root) / rel
    return path.is_dir() if kind == "design" else path.is_file()


def _root_of(conn) -> Path | None:
    """Workspace root from the board file `<root>/.omi/board/board.db` (None for an in-memory board)."""
    file = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    return Path(file).parents[2] if file else None


def _dict(conn, row, root: Path | None) -> dict:
    latest = conn.execute("SELECT max(number) FROM document_versions WHERE document_id=?", (row["id"],)).fetchone()[0]
    latest_sha = conn.execute("SELECT sha256 FROM document_versions WHERE document_id=? AND number=?",
                              (row["id"], latest)).fetchone()[0]
    approved = conn.execute("SELECT number, sha256 FROM document_versions WHERE id=?",
                            (row["approved_version_id"],)).fetchone() if row["approved_version_id"] else None
    superseded_by = conn.execute("SELECT path FROM documents WHERE id=?",
                                 (row["superseded_by_id"],)).fetchone() if row["superseded_by_id"] else None
    approved_number = approved[0] if approved else None
    return {"id": row["id"], "path": row["path"], "kind": row["kind"], "title": row["title"], "status": row["status"],
            "latest": latest, "approved_number": approved_number,
            "changed_since_approval": approved is not None and approved[1] != latest_sha,
            "missing": root is not None and not _exists(root, row["path"], row["kind"]),
            "approved_by": row["approved_by"], "approved_at": row["approved_at"],
            "superseded_by": superseded_by[0] if superseded_by else None,
            "created_at": row["created_at"], "updated_at": row["updated_at"]}


def get_doc(conn, ref: str) -> dict:
    """One document by workspace-relative path or id, with the latest version's content."""
    ref = str(ref)
    row = conn.execute("SELECT * FROM documents WHERE project_id=? AND (path=? OR (? AND id=?))",
                       (PROJECT_ID, _norm(ref), ref.isdigit(), int(ref) if ref.isdigit() else 0)).fetchone()
    if row is None:
        raise BoardError(f"no document {ref}")
    data = _dict(conn, row, _root_of(conn))
    data["content"] = conn.execute("SELECT content FROM document_versions WHERE document_id=? AND number=?",
                                   (row["id"], data["latest"])).fetchone()[0]
    return data


def list_docs(conn, kind=None, status=None) -> list[dict]:
    """Every document (no content), by kind then path; optional kind/status filters."""
    sql, args = "SELECT * FROM documents WHERE project_id=?", [PROJECT_ID]
    if kind:
        sql, args = sql + " AND kind=?", args + [kind]
    if status:
        sql, args = sql + " AND status=?", args + [status]
    root = _root_of(conn)
    return [_dict(conn, r, root) for r in conn.execute(sql + " ORDER BY kind, path", args).fetchall()]


def _row(conn, ref: str):
    ref = str(ref)
    row = conn.execute("SELECT * FROM documents WHERE project_id=? AND (path=? OR (? AND id=?))",
                       (PROJECT_ID, ref.rstrip("/"), ref.isdigit(), int(ref) if ref.isdigit() else 0)).fetchone()
    if row is None:
        raise BoardError(f"no document {ref}")
    return row


def version_content(conn, ref: str, number: int) -> str:
    """The stored content of one version of a document."""
    row = _row(conn, ref)
    found = conn.execute("SELECT content FROM document_versions WHERE document_id=? AND number=?",
                         (row["id"], number)).fetchone()
    if found is None:
        raise BoardError(f"{row['path']} has no version {number}")
    return found[0]


def approve(conn, root: Path, rel: str, by="user", actor="main") -> dict:
    """Sync this path, then approve its latest version."""
    # shortcut: actor is not recorded (see sync).
    rel = _norm(rel)
    sync(conn, root, [rel], actor)
    row = _row(conn, rel)
    latest = conn.execute("SELECT id FROM document_versions WHERE document_id=? ORDER BY number DESC LIMIT 1",
                          (row["id"],)).fetchone()[0]
    update_row(conn, "documents", row["id"], status="approved", approved_version_id=latest, approved_by=by,
               approved_at=conn.execute(f"SELECT {NOW_SQL}").fetchone()[0], superseded_by_id=None)
    return get_doc(conn, rel)


def supersede(conn, old_ref: str, new_ref: str, actor="main") -> dict:
    old, new = _row(conn, old_ref), _row(conn, new_ref)
    if old["id"] == new["id"]:
        raise BoardError("a document cannot supersede itself")
    update_row(conn, "documents", old["id"], status="superseded", superseded_by_id=new["id"])
    return get_doc(conn, old["path"])


def diff(conn, ref: str, from_n=None, to_n=None) -> str:
    """Unified diff between two versions; default approved (else empty) → latest."""
    row = _row(conn, ref)
    data = _dict(conn, row, None)
    from_n = data["approved_number"] if from_n is None else from_n
    to_n = data["latest"] if to_n is None else to_n
    old = version_content(conn, ref, from_n) if from_n else ""
    new = version_content(conn, ref, to_n)
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        f"{row['path']} v{from_n or 0}", f"{row['path']} v{to_n}"))
