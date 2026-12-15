import hashlib

from ..domain.doc_paths import doc_rel
from ..ports import Ports


def sync(p: Ports, paths=None, actor="main") -> dict:
    """Snapshot the given paths (default: every spec, plan and design folder plus the known documents)."""
    # shortcut: actor is not recorded yet (no document history table); kept for the CLI's common signature.
    known = p.documents.known_paths()
    rels = sorted({*p.files.scan(), *known}) if paths is None else list(dict.fromkeys(doc_rel(x) for x in paths))
    result = {"added": [], "versioned": [], "missing": []}
    for rel in rels:
        snap = p.files.snapshot(rel)
        if snap is None:
            result["missing"].append(rel)
            continue
        kind, title, content = snap
        sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        row = p.documents.find(rel)
        if row is None:
            doc_id = p.documents.insert_document(rel, kind, title)
            version_id = p.documents.add_version(doc_id, content, sha)
            if kind == "design" and p.files.has_legacy_marker(rel):
                p.documents.approve_legacy(doc_id, version_id)
            result["added"].append(rel)
            continue
        if p.documents.latest_sha(row["id"]) == sha:
            continue
        p.documents.add_version(row["id"], content, sha)   # append-only: v3 may repeat v1
        p.documents.update_title(row["id"], title)
        result["versioned"].append(rel)
    return result
