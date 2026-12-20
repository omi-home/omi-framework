"""quality-control <repo>: write the criteria of the features since the last release, run the quality control
agent on them, and read its acceptance.md back as a Stop (bugs for FAIL rows)."""
from ..domain.criteria import criteria_for
from ..domain.report import _carried_rows, _render_report
from ..ports import Board, Ports
from .bugs import bug_files, create_bug, sync_bug_files
from .features_since import features_since, unreleased_tasks
from ...pipeline.domain.stops import Stop
from ...shared.domain.errors import InfraError, SquadError
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad

ROLE = "quality-control-engineer"
LABEL = "quality-control"


def _chore_key(board: Board, repo: str) -> str:
    """Find or create the chore `Quality control before release of <repo>` (label quality-control, level high)."""
    title = f"Quality control before release of {repo}"
    for item in board.call("list", "--repo", repo):
        if item.get("kind") == "chore" and item.get("title") == title:
            return item["key"]
    key = board.call("add", "chore", title, "--repo", repo, "--level", "high")["key"]
    board.call("label", key, LABEL)
    return key


def _feature_files(board: Board, feature_key: str) -> set[str]:
    """Repo-relative files of the done tasks under a feature (its task files)."""
    files = set()
    for item in board.call("list", "--repo", board.show(feature_key).get("repo") or ""):
        if item.get("parent") == feature_key and item.get("kind") in ("task", "bug", "chore"):
            for f in item.get("files", []):
                files.add(f["path"] if isinstance(f, dict) else str(f))
    return files


def _previous(p: Ports, sq: Squad, key: str, criteria: list[dict], new_sha: str) -> tuple[list[dict], set[str]]:
    """PASS rows from the previous report whose feature saw no merge touching its task files since.
    Returns (carried rows, ids the agent must check)."""
    if not p.reports.has_report(key):
        return [], {row["id"] for row in criteria}
    prev_sha = p.reports.report_sha(key)
    if not prev_sha or prev_sha == new_sha:
        return [], {row["id"] for row in criteria}
    hb = hub_path(sq, p.board.show(key).get("repo") or "")
    prev = {row["id"]: row for row in p.reports.rows(key)}
    feature_files: dict[str, set[str]] = {}

    def touched(feature: str) -> bool:
        if feature not in feature_files:
            feature_files[feature] = _feature_files(p.board, feature)
        return p.git.touched(hb, prev_sha, new_sha, feature_files[feature])

    return _carried_rows(criteria, prev, p.reports.criterion_texts(key), touched)


def run(p: Ports, sq: Squad, repo: str) -> Stop:
    key = _chore_key(p.board, repo)
    # Task 1 reopens the feature of a failed-criterion bug, so features_since would skip it.
    open_bugs = [i["key"] for i in p.board.call("list", "--repo", repo)
                 if i.get("kind") == "bug" and i.get("title", "").startswith("Quality control ")
                 and i["title"].endswith(" failed") and i.get("status") not in ("done", "cancelled")]
    if open_bugs:
        raise SquadError(f"{repo}: quality-control bug(s) still open: {', '.join(open_bugs)}. "
                         "Run them, then quality-control again")
    if not p.git.has_hub(repo):
        raise SquadError(f"{repo}: no hub {sq.base_branch}")
    p.plan.push_base(repo)
    sha = p.git.hub_sha(repo)
    unreleased = unreleased_tasks(p, sq, repo)
    features = features_since(p, sq, repo, unreleased)
    criteria = [row for feature in features for row in criteria_for(feature, p.docs.read)]
    if not criteria:
        if unreleased:
            parents = []
            for task in unreleased:
                parent = task.get("parent")
                label = f"{parent} ({p.board.show(parent).get('status')})" if parent else "none"
                if label not in parents:
                    parents.append(label)
            raise SquadError(f"{repo}: {len(unreleased)} task(s) merged since the last release but no criteria to "
                             f"check: {', '.join(t['key'] for t in unreleased)}. "
                             f"Each needs a done feature with a spec or plan: {', '.join(parents)}")
    p.reports.make_run_folder(key)
    carried, check_ids = _previous(p, sq, key, criteria, sha)
    p.reports.write_criteria(key, [r for r in criteria if r["id"] in check_ids])
    if not check_ids:
        # F8: everything carries over; no agent run, just refresh the sha.
        rows = sorted(carried, key=lambda r: [c["id"] for c in criteria].index(r["id"]))
        p.reports.write_report(key, _render_report(sha, rows))
        return Stop(key, "passed", "")
    # F1: the previous report must not survive into this run (carried rows are already read above).
    p.reports.remove_report(key)
    # The cited specs and plans (the `source` before its last `:`) and a board snapshot, for the agent to read.
    cited = sorted({row["source"].rpartition(":")[0] or row["source"]
                    for row in criteria if row["id"] in check_ids and row.get("source")})
    p.reports.copy_context(key, cited)
    p.reports.snapshot_board(key)   # before `review`: a failure here must not strand the chore at review

    def remove_group() -> None:
        # hold no group, so the run's finish never _cleanups this chore (which would delete
        # acceptance.md/criteria.md that accept/require_accepted still need); a dead daemon must never
        # abort the run before acceptance.md is rewritten (F-70), so the InfraError is swallowed here.
        try:
            p.containers.remove_group(key)
        except InfraError:
            pass

    handle = None
    # F7: stage review while the rev slot is held, so slots._stale sees the lock as live.
    # Fix round 2: always end done (never back to `before`, e.g. ready, which next_tasks would list);
    # _chore_key/reports find the chore whatever its stage.
    try:
        handle = p.locks.lock_live(f"live-{key}")   # so `status` sees the running chore as live, not orphaned
        p.board.move_stage(key, "review")
        # extra=("browser",): the container is created from the browser image, not the base one (F-68).
        outcome = p.agents.agent_run(
            key, kind="rev", role=ROLE, level="high", finish=False, extra=("browser",),
            fresh=lambda h, m, e: h.build_cmd(f"/runs/{key}/criteria.md", ROLE, m, e)) or p.agents.collect(key)
    except BaseException:
        remove_group()   # hold no group even when the run raises, so finish never _cleanups this chore
        raise
    finally:
        p.locks.unlock(handle)
        p.board.move_stage(key, "done")
    if outcome.kind != "ok":
        remove_group()
        return Stop(key, outcome.kind, outcome.detail)
    # The agent wrote acceptance.md for the ids it checked; merge carried PASS rows back in criteria order.
    if not p.reports.has_report(key):
        remove_group()
        return Stop(key, "blocked", "quality control agent wrote no acceptance.md")
    checked = {row["id"]: row for row in p.reports.rows(key)}
    carried_by_id = {r["id"]: r for r in carried}
    rows = []
    for crit in criteria:
        if crit["id"] in checked:
            # F4: only `quality-control accept` sets accepted; clear whatever the agent wrote.
            row = {**checked[crit["id"]], "accepted": None, "text": crit["text"]}
            if row.get("evidence", "").startswith("accepted:"):
                row["evidence"] = row["evidence"].removeprefix("accepted:").strip()
            rows.append(row)
        elif crit["id"] in carried_by_id:
            rows.append(carried_by_id[crit["id"]])
        else:
            # F2: the agent was asked to check this criterion and did not report it.
            rows.append({"id": crit["id"], "feature": crit["feature"], "result": "CANNOT_CHECK",
                         "evidence": "not reported by the quality control agent", "expected_vs_seen": "",
                         "files": "", "accepted": None, "text": crit["text"]})
    p.reports.write_report(key, _render_report(sha, rows))
    remove_group()   # only after the rewrite: a dead daemon cannot leave the agent's raw file trusted
    failed = [r for r in rows if r["result"] == "FAIL"]
    cannot = [r for r in rows if r["result"] == "CANNOT_CHECK" and not r.get("accepted")]
    if failed:
        detail_parts = []
        for row in failed:
            # F11: Files come from the owning plan task only; none found -> `needs plan` below.
            files = bug_files(p.board, row["id"].rsplit(".", 1)[0], row)
            bug = create_bug(p.board, repo, row, files)
            if files:
                sync_bug_files(p.board, bug, files)
                detail_parts.append(f"{row['id']} -> {bug}")
            else:
                detail_parts.append(f"{row['id']} needs plan")
        ids = ", ".join(r["id"] for r in failed)
        return Stop(key, "failed", f"{ids}: " + "; ".join(detail_parts))
    if cannot:
        detail = ", ".join(f"{r['id']}: {r.get('evidence', '')}" for r in cannot)
        return Stop(key, "cannot_check", detail)
    return Stop(key, "passed", "")
