from ..domain.doc_paths import norm
from ..domain.review_state import next_step
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def get_doc(p: Ports, ref: str) -> dict:
    """One document by workspace-relative path or id, with the latest version's content."""
    row = p.documents.require(norm(ref) if not str(ref).isdigit() else str(ref))
    data = p.documents.full_dict(row)
    data["missing"] = not p.files.exists(data["path"], data["kind"])
    return data


def list_docs(p: Ports, kind=None, status=None) -> list[dict]:
    """Every document (no content), by kind then path; optional kind/status filters."""
    out = []
    for r in p.documents.filtered(kind, status):
        d = p.documents.doc_dict(r)
        d["missing"] = not p.files.exists(d["path"], d["kind"])
        d["review"] = "-"
        if d["kind"] == "plan":
            review = p.reviews.latest(d["id"])
            reviewed = p.documents.version_content(d["id"], review["version"]) if review else None
            approved = (p.documents.version_content(d["id"], d["approved_number"])
                        if d["approved_number"] is not None else None)
            current = p.documents.version_content(d["id"], d["latest"])
            state = next_step(review, reviewed, approved, current).state
            d["review"] = f"skipped ({review['reason']})" if review and review["kind"] == "skipped" else state
        out.append(d)
    return out


def version_content(p: Ports, ref: str, number: int) -> str:
    """The stored content of one version of a document."""
    row = p.documents.require(ref)
    found = p.documents.version_content(row["id"], number)
    if found is None:
        raise BoardError(f"{row['path']} has no version {number}")
    return found
