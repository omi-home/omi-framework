"""SqliteDocuments adapter: the adapter methods the documents use cases call, exercised directly."""
import pytest
from helpers import make_root

from omi_board.documents.adapters.sqlite_documents import SqliteDocuments
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

SPEC = "docs/specs/shop.md"


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, SqliteDocuments(conn)
    conn.close()


def test_sqlite_documents_round_trip(board):
    conn, repo = board
    with transaction(conn):
        assert repo.known_paths() == []
        assert repo.require(SPEC) is None
        doc_id = repo.insert_document(SPEC, "spec", "Shop")
        assert repo.known_paths() == [SPEC]
        row = repo.require(SPEC)
        assert (row["id"], row["path"], row["kind"], row["title"], row["status"]) == (doc_id, SPEC, "spec", "Shop", "draft")
        assert repo.latest_version(doc_id)[0] is None
        v1 = repo.add_version(doc_id, "content-1", "sha-1")
        assert repo.latest_sha(doc_id) == "sha-1"
        assert repo.latest_version(doc_id)[0] == v1
        assert repo.version_number(v1) == 1
        assert repo.version_shas(doc_id) == ["sha-1"]
        assert repo.version_content(doc_id, 1) == "content-1"
        v2 = repo.add_version(doc_id, "content-2", "sha-2")
        assert repo.version_number(v2) == 2
        assert repo.version_content(doc_id, 1) == "content-1"
        assert repo.latest_version(doc_id)[0] == v2
        assert repo.path_of(doc_id) == SPEC
        assert repo.version_numbers(doc_id) == [1, 2]
        assert repo.version_content(doc_id, 9) is None
        assert repo.require("docs/specs/gone.md") is None
        assert repo.require_by_id(999) is None  # adapter-only reads below stay off the Protocol


def test_sqlite_documents_dict_and_updates(board):
    conn, repo = board
    with transaction(conn):
        doc_id = repo.insert_document(SPEC, "spec", "Shop")
        other_id = repo.insert_document("docs/specs/shop2.md", "spec", "Shop 2")
        repo.add_version(doc_id, "old\n", "sha-old")
        repo.approve_legacy(doc_id, repo.latest_version(doc_id)[0])
        d = repo.doc_dict(repo.require(SPEC), root=None)
        assert (d["path"], d["status"], d["approved_number"], d["changed_since_approval"]) == (SPEC, "approved", 1, False)
        assert d["approved_by"] == "legacy" and d["approved_at"]
        repo.add_version(doc_id, "new\n", "sha-new")
        assert repo.doc_dict(repo.require(SPEC), root=None)["changed_since_approval"] is True
        repo.set_approved(doc_id, repo.latest_version(doc_id)[0], "alice")
        d = repo.doc_dict(repo.require(SPEC), root=None)
        assert (d["approved_by"], d["approved_number"], d["changed_since_approval"]) == ("alice", 2, False)
        repo.set_superseded(doc_id, other_id)
        d = repo.doc_dict(repo.require(SPEC), root=None)
        assert (d["status"], d["superseded_by"]) == ("superseded", "docs/specs/shop2.md")
        repo.update_title(doc_id, "Renamed")
        assert repo.require(SPEC)["title"] == "Renamed"
        rows = repo.filtered(None, None)
        assert [r["path"] for r in rows] == [SPEC, "docs/specs/shop2.md"]
        assert [r["path"] for r in repo.filtered("spec", None)] == [SPEC, "docs/specs/shop2.md"]
        assert [r["path"] for r in repo.filtered(None, "superseded")] == [SPEC]
        assert repo.full_dict(repo.require(SPEC))["content"] == "new\n"
        with pytest.raises(BoardError, match="no document"):
            repo.require_or_raise("docs/specs/gone.md")
