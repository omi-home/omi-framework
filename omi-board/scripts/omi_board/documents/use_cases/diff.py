import difflib

from ..domain.doc_paths import norm
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def diff(p: Ports, ref: str, from_n=None, to_n=None) -> str:
    """Unified diff between two versions; default approved (else empty) → latest."""
    row = p.documents.require(norm(ref) if not str(ref).isdigit() else str(ref))
    data = p.documents.doc_dict(row)
    from_n = data["approved_number"] if from_n is None else from_n
    to_n = data["latest"] if to_n is None else to_n
    found_from = p.documents.version_content(row["id"], from_n) if from_n else ""
    if from_n and found_from is None:
        raise BoardError(f"{row['path']} has no version {from_n}")
    found_to = p.documents.version_content(row["id"], to_n)
    if found_to is None:
        raise BoardError(f"{row['path']} has no version {to_n}")
    old, new = found_from or "", found_to
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        f"{row['path']} v{from_n or 0}", f"{row['path']} v{to_n}"))
