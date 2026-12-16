from ..domain.doc_paths import norm
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def _ref(ref: str) -> str:
    return norm(ref) if not str(ref).isdigit() else str(ref)


def supersede(p: Ports, old_ref: str, new_ref: str, actor="main") -> dict:
    old, new = p.documents.require(_ref(old_ref)), p.documents.require(_ref(new_ref))
    if old["id"] == new["id"]:
        raise BoardError("a document cannot supersede itself")
    p.documents.set_superseded(old["id"], new["id"])
    data = p.documents.full_dict(p.documents.require(old["path"]))
    data["missing"] = not p.files.exists(data["path"], data["kind"])
    return data
