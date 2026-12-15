from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def supersede(p: Ports, old_ref: str, new_ref: str, actor="main") -> dict:
    old, new = p.documents.require_row_or_raise(old_ref), p.documents.require_row_or_raise(new_ref)
    if old["id"] == new["id"]:
        raise BoardError("a document cannot supersede itself")
    p.documents.set_superseded(old["id"], new["id"])
    return p.documents.full_dict(p.documents.require_row_or_raise(old["path"]))
