from omi_board.shared.domain.errors import BoardError

FOLDERS = {"docs/specs": "spec", "docs/plans": "plan", "docs/design": "design"}
TEXT_SUFFIXES = {".md", ".html", ".css", ".js", ".txt"}
MAX_FILE_BYTES = 512 * 1024
LEGACY_MARKER = "approved"   # design folders approved before 0.3.0 hold this file


def norm(rel: str) -> str:
    """Workspace-relative POSIX path without a trailing slash; an empty, "." or ".." part is refused."""
    rel = str(rel).rstrip("/")
    if any(part in ("", ".", "..") for part in rel.split("/")):
        raise BoardError(f"{rel or '(empty)'}: a document path has no empty, '.' or '..' part")
    return rel


def kind_of(rel: str) -> str:
    parts = rel.split("/")
    if len(parts) == 3 and parts[:2] == ["docs", "design"]:
        return "design"
    if len(parts) == 3 and rel.endswith(".md") and "/".join(parts[:2]) in ("docs/specs", "docs/plans"):
        return FOLDERS["/".join(parts[:2])]
    raise BoardError(f"{rel} is not a docs/specs/*.md, docs/plans/*.md or docs/design/<feature> path")


def doc_rel(rel: str) -> str:
    """`norm`, with a file inside a design folder cut to the folder (kept only for `sync`, which snapshots folders)."""
    rel = norm(rel)
    if rel.startswith("docs/design/"):
        return "/".join(rel.split("/")[:3])
    return rel


def title_of(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            for suffix in (" Implementation Plan", " Plan"):
                if title.endswith(suffix):
                    return title[: -len(suffix)].strip()
            return title
    return fallback


def lf(text: str) -> str:
    """CRLF and lone CR to LF, so the sha256, content and diff match on Windows, Linux and git autocrlf."""
    return text.replace("\r\n", "\n").replace("\r", "\n")
