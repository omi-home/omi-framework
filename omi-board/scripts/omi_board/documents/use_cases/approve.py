from ...plans.domain.plan_parser import parse_plan
from ...plans.domain.run_steps import line as check_line
from ...shared.domain.errors import BoardError
from ..domain.doc_paths import kind_of, norm
from ..ports import Ports


def approve(p: Ports, rel: str, by="user", actor="main", repo: str | None = None,
            no_review: str | None = None) -> dict:
    """Sync this path, then approve its latest version.

    For a plan, its files-check findings refuse when they belong to an open task and warn when they belong to a
    closed one; without a repo the check does not run and the approval carries that warning instead.
    """
    # shortcut: actor is not recorded (see sync).
    rel = norm(rel)
    if no_review is not None:
        if kind_of(rel) != "plan":
            raise BoardError("--no-review is only for plans")
        if not no_review.strip():
            raise BoardError("--no-review needs a reason")
    warnings: list[str] = []
    snap = p.files.snapshot(rel)
    if snap and snap[0] == "plan":
        if repo is None:
            warnings = ["Files not checked: pass --repo <repo>"]
        else:
            found = p.plans.files_check(parse_plan(snap[2], rel), repo)
            closed_tasks = p.items.closed_tasks(rel)
            stale = [f for f in found if f["task"] not in closed_tasks]
            if stale:
                raise BoardError("\n".join(check_line(f) for f in stale))
            warnings = [f"{check_line(f)} ({closed_tasks[f['task']]} task)" for f in found]
    p.syncer.sync([rel], actor)
    row = p.documents.require(rel)
    latest = p.documents.latest_version(row["id"])
    p.documents.set_approved(row["id"], latest, by)
    if no_review is not None:
        p.reviews.add(row["id"], latest, 1, "skipped", no_review, [])
    data = p.documents.full_dict(p.documents.require(rel))
    data["missing"] = not p.files.exists(data["path"], data["kind"])
    if warnings:
        data["warnings"] = warnings
    return data
