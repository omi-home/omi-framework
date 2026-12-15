from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def supersede(p: Ports, old_ref: str, new_ref: str, actor="main") -> dict:
    old, new = p.documents.require(old_ref), p.documents.require(new_ref)
    if old["id"] == new["id"]:
        raise BoardError("a document cannot supersede itself")
    p.documents.set_superseded(old["id"], new["id"])
    data = p.documents.full_dict(p.documents.require(old["path"]))
    data["missing"] = (not p.files.exists(data["path"], data["kind"])) if getattr(p.files, "root", None) is not None else False
    return data
