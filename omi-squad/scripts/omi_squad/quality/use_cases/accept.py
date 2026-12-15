"""Accepting CANNOT_CHECK rows by hand, and the release gate on the newest report for a sha."""
from ..domain.report import _render_report, _with_texts, parse_report
from ..ports import Ports
from ...shared.domain.errors import SquadError
from ...shared.domain.squad import Squad


def accept(p: Ports, sq: Squad, repo: str, ids: list[str] | None, reason: str) -> dict:
    reports = p.reports.reports(repo)
    found = reports[0] if reports else None
    if not found:
        raise SquadError(f"{repo}: no quality control report to accept")
    key, path = found
    rows = parse_report(path)
    wanted = set(ids) if ids else None
    accepted = []
    for row in rows:
        if row["result"] == "CANNOT_CHECK" and (wanted is None or row["id"] in wanted):
            row["accepted"] = reason
            row["evidence"] = f"accepted: {reason}"
            accepted.append(row["id"])
    if ids and not accepted:
        raise SquadError(f"{repo}: no CANNOT_CHECK row for {', '.join(ids)}")
    sha = p.reports.report_sha(path) or ""
    path.write_text(_render_report(sha, rows), encoding="utf-8", newline="\n")
    return {"repo": repo, "key": key, "sha": sha, "accepted": accepted, "reason": reason,
            "rows": _with_texts(rows, p.reports.criterion_texts(key))}


def require_accepted(p: Ports, sq: Squad, repo: str, sha: str) -> list[dict]:
    """The gate: the newest report matches `sha` and every row is PASS or accepted. Returns its rows (with
    criterion texts) for the release notes; raises SquadError naming the quality-control command otherwise."""
    def refuse():
        raise SquadError(f"{repo}: no accepted quality control for develop {sha[:7]}; "
                         f"run 'omi_squad.py quality-control {repo}'")
    # A report for this sha wins over any newer-mtime stale report (duplicate chores, coarse mtimes).
    found = next((r for r in p.reports.reports(repo) if p.reports.report_sha(r[1]) == sha), None)
    if not found:
        refuse()
    key, path = found
    rows = _with_texts(parse_report(path), p.reports.criterion_texts(key))
    # F3/F5: refuse unless every row is PASS or accepted; an empty report for this sha is accepted (see run).
    if any(r["result"] != "PASS" and not r.get("accepted") for r in rows):
        refuse()
    return rows


def not_verified(rows: list[dict]) -> list[str]:
    """Release-notes lines for accepted rows: `- <id>: <text> (<reason>)`."""
    return [f"- {r['id']}: {r.get('text', '')} ({r['accepted']})" for r in rows if r.get("accepted")]
