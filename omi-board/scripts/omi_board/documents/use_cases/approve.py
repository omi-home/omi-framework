from ..domain.doc_paths import norm
from ..ports import Ports


def approve(p: Ports, rel: str, by="user", actor="main") -> dict:
    """Sync this path, then approve its latest version."""
    # shortcut: actor is not recorded (see sync).
    rel = norm(rel)
    p.syncer.sync([rel], actor)
    row = p.documents.require_row_or_raise(rel)
    latest = p.documents.latest_version(row["id"])[0]
    p.documents.set_approved(row["id"], latest, by)
    return p.documents.full_dict(p.documents.require_row_or_raise(rel))
