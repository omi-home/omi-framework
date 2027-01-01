"""Accepting CANNOT_CHECK rows by hand, and the release gate on the newest report for a sha."""
from .features_since import features_since, unreleased_tasks
from .parent_status import settle
from ..domain.criteria import criteria_for, with_deleted_rows
from ..domain.report import _render_report, _with_partial, _with_texts, partial_line, stand_in
from ..ports import Ports
from ...shared.domain.errors import SquadError
from ...shared.domain.squad import Squad


def accept(p: Ports, sq: Squad, repo: str, ids: list[str] | None, reason: str) -> dict:
    reports = p.reports.reports(repo)
    key = reports[0] if reports else None
    if not key:
        raise SquadError(f"{repo}: no quality control report to accept")
    rows = p.reports.rows(key)
    wanted = set(ids) if ids else None
    accepted = []
    for row in rows:
        if row["result"] == "CANNOT_CHECK" and (wanted is None or row["id"] in wanted):
            row["accepted"] = reason
            row["evidence"] = f"accepted: {reason}"
            accepted.append(row["id"])
    if ids and not accepted:
        raise SquadError(f"{repo}: no CANNOT_CHECK row for {', '.join(ids)}")
    sha = p.reports.report_sha(key) or ""
    text = _render_report(sha, rows)
    partial = partial_line(p.reports.report_text(key) or "")
    if partial:
        text = _with_partial(text, partial)
    # Before the write, so an error here accepts nothing.
    criteria = []
    if sha == p.git.hub_sha(repo):   # an older report says nothing about what was merged since
        items = {item["key"]: item for item in p.board.call("list", "--repo", repo)}
        keys = list(dict.fromkeys(row["id"].rsplit(".", 1)[0] for row in rows))
        features = [items[key] for key in keys if key in items]
        seen = set(keys)
        features += [item for item in features_since(p, repo, unreleased_tasks(p, sq, repo))
                     if item["key"] not in seen]
        criteria = [row for feature in features for row in criteria_for(feature, p.docs.read)]
        criteria = with_deleted_rows(criteria, rows, set(items),
                                     p.reports.criterion_texts(key), p.reports.criterion_sources(key))
    p.reports.write_report(key, text)
    settle(p, criteria, rows)
    return {"repo": repo, "key": key, "sha": sha, "accepted": accepted, "reason": reason,
            "rows": _with_texts(rows, p.reports.criterion_texts(key))}


def require_accepted(p: Ports, sq: Squad, repo: str, sha: str) -> list[dict]:
    """The gate: the newest report matches `sha` and every row is PASS or accepted. Returns its rows (with
    criterion texts) for the release notes; raises SquadError naming the quality-control command otherwise."""
    def refuse():
        raise SquadError(f"{repo}: no accepted quality control for develop {sha[:7]}; "
                         f"run 'omi_squad.py quality-control {repo}'")
    # A report for this sha wins over any newer-mtime stale report (duplicate chores, coarse mtimes).
    key = next((k for k in p.reports.reports(repo) if p.reports.report_sha(k) == sha), None)
    if not key:
        refuse()
    rows = _with_texts(p.reports.rows(key), p.reports.criterion_texts(key))
    # F3/F5: refuse unless every row is PASS or accepted; an empty report for this sha is accepted (see run).
    if any(r["result"] != "PASS" and not r.get("accepted") for r in rows):
        refuse()
    return rows


def not_verified(rows: list[dict]) -> list[str]:
    """Release-notes lines `- <id>: <text> (<why>)`: the reason of an accepted row, the evidence of a stand-in one."""
    return [f"- {r['id']}: {r.get('text', '')} ({r.get('accepted') or r['evidence']})"
            for r in rows if r.get("accepted") or stand_in(r)]
