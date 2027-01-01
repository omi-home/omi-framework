"""SqlitePlanReviews adapter: reviews of a plan and their findings."""
import sqlite3

import pytest
from helpers import make_root

from omi_board.documents.adapters.sqlite_documents import SqliteDocuments
from omi_board.documents.adapters.sqlite_plan_reviews import SqlitePlanReviews
from omi_board.shared.adapters.sqlite.connection import open_board, transaction

PLAN = "docs/plans/shop.md"


def _finding(severity="bug", line_start=5, task_number=1, text="a caller is in no Files"):
    return {"severity": severity, "line_start": line_start, "task_number": task_number, "text": text}


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    docs = SqliteDocuments(conn)
    with transaction(conn):
        doc_id = docs.insert_document(PLAN, "plan", "Shop")
        v1 = docs.add_version(doc_id, "# Shop\n", "sha-1")
        v2 = docs.add_version(doc_id, "# Shop v2\n", "sha-2")
    yield conn, SqlitePlanReviews(conn), doc_id, (v1, v2)
    conn.close()


def test_add_then_latest_round_trips(board):
    conn, reviews, doc_id, (v1, _) = board
    with transaction(conn):
        review_id = reviews.add(doc_id, v1, 1, "reviewed", None, [
            _finding(severity="bug", line_start=5, task_number=1, text="a caller is in no Files"),
            _finding(severity="q", line_start=9, task_number=None, text="is this in scope?"),
        ])
    assert isinstance(review_id, int)
    assert reviews.latest(doc_id) == {
        "id": review_id, "round": 1, "kind": "reviewed", "reason": None, "version": 1,
        "findings": [
            {"number": 1, "severity": "bug", "line_start": 5, "task_number": 1,
             "text": "a caller is in no Files", "answer": None},
            {"number": 2, "severity": "q", "line_start": 9, "task_number": None,
             "text": "is this in scope?", "answer": None},
        ],
    }
    assert tuple(conn.execute("SELECT document_id, version_id FROM plan_reviews WHERE id=?", (review_id,)).fetchone()) == (doc_id, v1)


def test_latest_is_the_second_of_two_reviews(board):
    conn, reviews, doc_id, (v1, v2) = board
    with transaction(conn):
        first = reviews.add(doc_id, v1, 1, "reviewed", None, [_finding(text="first")])
        second = reviews.add(doc_id, v2, 2, "reviewed", None, [_finding(severity="risk", line_start=7, text="second")])
    assert first < second
    assert reviews.latest(doc_id) == {
        "id": second, "round": 2, "kind": "reviewed", "reason": None, "version": 2,
        "findings": [
            {"number": 1, "severity": "risk", "line_start": 7, "task_number": 1,
             "text": "second", "answer": None},
        ],
    }


def test_answer_fills_one_finding_only(board):
    conn, reviews, doc_id, (v1, _) = board
    with transaction(conn):
        review_id = reviews.add(doc_id, v1, 1, "reviewed", None, [_finding(text="one"), _finding(text="two")])
        reviews.answer(review_id, 2, "rejected: intentional")
    assert [f["answer"] for f in reviews.latest(doc_id)["findings"]] == [None, "rejected: intentional"]


def test_add_records_the_version_the_reviewer_read(board):
    conn, reviews, doc_id, (v1, v2) = board
    with transaction(conn):
        review_id = reviews.add(doc_id, v1, 2, "reviewed", None, [])
    assert reviews.latest(doc_id)["version"] == 1
    assert tuple(conn.execute("SELECT version_id FROM plan_reviews WHERE id=?", (review_id,)).fetchone()) == (v1,)


def test_document_without_review_gives_none(board):
    conn, reviews, doc_id, (v1, _) = board
    docs = SqliteDocuments(conn)
    with transaction(conn):
        other_id = docs.insert_document("docs/plans/other.md", "plan", "Other")
        docs.add_version(other_id, "# Other\n", "sha-other")
        reviews.add(doc_id, v1, 1, "skipped", "no quota", [])
    assert reviews.latest(other_id) is None
    assert reviews.latest(doc_id)["kind"] == "skipped"
    assert reviews.latest(doc_id)["reason"] == "no quota"
    assert reviews.latest(doc_id)["findings"] == []


def test_plan_reviews_refuses_round_three(board):
    conn, reviews, doc_id, (v1, _) = board
    with pytest.raises(sqlite3.IntegrityError), transaction(conn):
        reviews.add(doc_id, v1, 3, "reviewed", None, [])
    assert reviews.latest(doc_id) is None


def test_a_finding_keeps_5_10(board):
    conn, reviews, doc_id, (v1, _) = board
    with transaction(conn):
        reviews.add(doc_id, v1, 1, "reviewed", None, [
            _finding(task_number=1),
            _finding(task_number="5.10"),
            _finding(task_number=None),
        ])
    assert [f["task_number"] for f in reviews.latest(doc_id)["findings"]] == [1, "5.10", None]
    assert [tuple(r) for r in conn.execute(
        "SELECT task_number, sub_number FROM plan_review_findings ORDER BY number")] == [
        (1, 0), (5, 10), (None, 0)]


def test_review_and_finding_constraints(board):
    conn, reviews, doc_id, (v1, _) = board
    with transaction(conn):
        review_id = reviews.add(doc_id, v1, 1, "reviewed", None, [])
    with pytest.raises(sqlite3.IntegrityError), transaction(conn):
        conn.execute("INSERT INTO plan_reviews(document_id, version_id, round, kind) VALUES (?,?,1,'reviewed')",
                     (999, v1))
    with pytest.raises(sqlite3.IntegrityError), transaction(conn):
        conn.execute("INSERT INTO plan_reviews(document_id, version_id, round, kind) VALUES (?,?,1,'reviewed')",
                     (doc_id, 999))
    with pytest.raises(sqlite3.IntegrityError), transaction(conn):
        conn.execute("INSERT INTO plan_reviews(document_id, version_id, round, kind) VALUES (?,?,1,'unknown')",
                     (doc_id, v1))
    with pytest.raises(sqlite3.IntegrityError), transaction(conn):
        conn.execute("INSERT INTO plan_review_findings(plan_review_id, number, severity, line_start, text)"
                     " VALUES (?,1,'nit',5,'x')", (review_id,))
    with pytest.raises(sqlite3.IntegrityError), transaction(conn):
        conn.execute("INSERT INTO plan_review_findings(plan_review_id, number, severity, line_start, text)"
                     " VALUES (?,1,'bug',5,'x'), (?,1,'risk',6,'y')", (review_id, review_id))
    with pytest.raises(sqlite3.IntegrityError), transaction(conn):
        conn.execute("INSERT INTO plan_review_findings(plan_review_id, number, severity, line_start, text)"
                     " VALUES (999,1,'bug',5,'x')")
    assert "plan_reviews_document_id" in [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='plan_reviews'")]
