from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def get_doc(p: Ports, ref: str) -> dict:
    """One document by workspace-relative path or id, with the latest version's content."""
    row = p.documents.require(ref)
    data = p.documents.full_dict(row)
    data["missing"] = (not p.files.exists(data["path"], data["kind"])) if getattr(p.files, "root", None) is not None else False
    return data


def list_docs(p: Ports, kind=None, status=None) -> list[dict]:
    """Every document (no content), by kind then path; optional kind/status filters."""
    out = []
    for r in p.documents.filtered(kind, status):
        d = p.documents.doc_dict(r)
        d["missing"] = (not p.files.exists(d["path"], d["kind"])) if getattr(p.files, "root", None) is not None else False
        out.append(d)
    return out


def version_content(p: Ports, ref: str, number: int) -> str:
    """The stored content of one version of a document."""
    row = p.documents.require(ref)
    found = p.documents.version_content(row["id"], number)
    if found is None:
        raise BoardError(f"{row['path']} has no version {number}")
    return found
