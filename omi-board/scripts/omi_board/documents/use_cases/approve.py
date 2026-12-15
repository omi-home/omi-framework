from ..domain.doc_paths import doc_rel
from ..ports import Ports


def approve(p: Ports, rel: str, by="user", actor="main") -> dict:
    """Sync this path, then approve its latest version."""
    # shortcut: actor is not recorded (see sync).
    rel = doc_rel(rel)
    p.syncer.sync([rel], actor)
    row = p.documents.require(rel)
    latest = p.documents.latest_version(row["id"])
    p.documents.set_approved(row["id"], latest, by)
    data = p.documents.full_dict(p.documents.require(rel))
    data["missing"] = (not p.files.exists(data["path"], data["kind"])) if getattr(p.files, "root", None) is not None else False
    return data
