"""quality-control <repo>: write the criteria of the features in review or in QC, and of the done ones with work
since the last release, run the quality control agent on them, and read its acceptance.md back as a Stop (bugs
for FAIL rows)."""
from collections.abc import Callable

from ..domain.criteria import criteria_for, merge_equal
from ..domain.docker_changes import Resource, changes
from ..domain.report import (PARTIAL, _carried_rows, _render_report, _with_partial, parse_report, partial_line,
                             stand_in)
from ..ports import Board, Ports
from .bugs import bug_files, create_bug, open_qc_bugs, sync_bug_files
from .features_since import features_since, unreleased_tasks
from .parent_status import settle, start
from ...pipeline.domain.stops import Stop
from ...shared.domain.errors import InfraError, SquadError
from ...shared.domain.kinds import is_group, owner_of
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad

ROLE = "quality-control-engineer"
LABEL = "quality-control"
NOT_REPORTED = "not reported by the quality control agent"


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
    items = board.call("list", "--repo", board.show(feature_key).get("repo") or "")
    by_key = {i["key"]: i for i in items}
    for item in items:
        if not is_group(item) and owner_of(item, by_key) == feature_key \
                and item.get("kind") in ("task", "bug", "chore"):
            for f in item.get("files", []):
                files.add(f["path"] if isinstance(f, dict) else str(f))
    return files


def _features(row: dict) -> list[str]:
    """Every feature a criterion stands for: more than one when merge_equal merged it."""
    return row.get("features") or [row["feature"]]


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()) == " ".join(b.split())


def _previous(p: Ports, sq: Squad, key: str, criteria: list[dict], new_sha: str) -> tuple[list[dict], set[str]]:
    """PASS rows from the previous report whose feature saw no merge touching its task files since; of a report a
    cut-off run left for this sha, every row it reported, whatever its result. Returns (carried rows, ids the agent
    must check)."""
    if not p.reports.has_report(key):
        return [], {row["id"] for row in criteria}
    prev_sha = p.reports.report_sha(key)
    if prev_sha == new_sha and partial_line(p.reports.report_text(key) or ""):
        prev = {row["id"]: row for row in p.reports.rows(key)
                if row["evidence"] != NOT_REPORTED and not (sq.quality_control_docker and stand_in(row))}
        carried = [{**prev[row["id"]], "text": row["text"]} for row in criteria
                   if row["id"] in prev and _same(prev[row["id"]].get("text", ""), row["text"])]
        return carried, {row["id"] for row in criteria} - {row["id"] for row in carried}
    if not prev_sha or prev_sha == new_sha:
        return [], {row["id"] for row in criteria}
    hb = hub_path(sq, p.board.show(key).get("repo") or "")
    prev = {row["id"]: row for row in p.reports.rows(key)
            if not (sq.quality_control_docker and stand_in(row))}   # real Docker is there now: check those again
    feature_files: dict[str, set[str]] = {}

    def touched(feature: str) -> bool:
        if feature not in feature_files:
            feature_files[feature] = _feature_files(p.board, feature)
        return p.git.touched(hb, prev_sha, new_sha, feature_files[feature])

    texts = p.reports.criterion_texts(key)
    carried, check = [], set()
    for row in criteria:   # a criterion features share is checked again when any of them saw a merge
        kept, asked = _carried_rows([row], prev, texts, lambda _, row=row: any(map(touched, _features(row))))
        carried += kept
        check |= asked
    return carried, check


def _merged_rows(criteria: list[dict], reported: list[dict], carried: list[dict]) -> list[dict]:
    """The rows the agent reported for the ids it checked and the carried PASS rows, in criteria order."""
    checked = {row["id"]: row for row in reported}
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
                         "evidence": NOT_REPORTED, "expected_vs_seen": "",
                         "files": "", "accepted": None, "text": crit["text"]})
    return rows


def _whole_rows(text: str) -> list[dict]:
    """The rows of a report cut off while it was written: only a line closed by its last `|` counts."""
    return parse_report("\n".join(line for line in text.splitlines()
                                  if line.rstrip().endswith("|") and not line.rstrip().endswith("\\|")))


def _keep_partial(p: Ports, key: str, sha: str, criteria: list[dict], check_ids: set[str],
                  carried: list[dict]) -> str | None:
    """A run that ended with no finished report: its whole rows, when its acceptance.md names this sha, and the
    carried rows are written back as a partial report, the rest `CANNOT_CHECK` (the next run for this sha asks only
    for those). Else no row is kept and the agent's file goes. Returns the `<n> of <m> criteria kept` note, None
    when nothing was kept."""
    reported = []
    prev_sha = p.reports.report_sha(key) if p.reports.has_report(key) else None
    if prev_sha and len(prev_sha) >= 7 and sha.startswith(prev_sha):
        reported = [row for row in _whole_rows(p.reports.report_text(key) or "") if row["id"] in check_ids]
    if not reported and not carried:
        p.reports.remove_report(key)
        return None
    kept = f"{len({row['id'] for row in reported})} of {len(check_ids)} criteria kept"
    text = _with_partial(_render_report(sha, _merged_rows(criteria, reported, carried)), f"{PARTIAL} {kept}")
    p.reports.write_report(key, text)
    return kept


def _progress(p: Ports, key: str, criteria: list[dict], check_ids: set[str],
              carried: list[dict]) -> Callable[[], tuple[int, int]]:
    """What a beat reports: the carried PASS rows plus the whole rows of asked criteria in acceptance.md."""
    total = len(criteria)

    def read() -> tuple[int, int]:
        written = {row["id"] for row in _whole_rows(p.reports.report_text(key) or "") if row["id"] in check_ids}
        return len(carried) + len(written), total

    return read


def _keep_partial_or_remove(p: Ports, key: str, *args) -> None:
    """For a run that raised: `_keep_partial`, or no acceptance.md at all when that fails, so no raw agent file can
    pass the release gate. Raises nothing: the run's own exception goes on."""
    try:
        _keep_partial(p, key, *args)
    except Exception:
        try:
            p.reports.remove_report(key)
        except Exception:
            pass   # nothing more to do here; the run's exception says what went wrong


def _joined(detail: str, notes: list[str]) -> str:
    return "; ".join([*([detail] if detail else []), *notes])


def _stand_in_notes(rows: list[dict]) -> list[str]:
    ids = [row["id"] for row in rows if stand_in(row)]
    return [f"not on real Docker: {', '.join(ids)}"] if ids else []


def _leave_docker(p: Ports, sq: Squad, key: str, before: dict[str, dict[str, Resource]],
                  kept: list[str]) -> list[str]:
    """Hold no group, so the run's finish never _cleanups this chore (which would delete acceptance.md/criteria.md
    that accept/require_accepted still need). With the host's Docker also remove what the run made there; returns
    the notes on what else changed and what stayed (`kept`: what the clean before the run left, named only when it
    could not be tried again). A dead daemon never aborts the run (F-70)."""
    changed, stayed = [], kept
    try:
        p.containers.remove_group(key)
        if sq.quality_control_docker:
            stayed = p.host_docker.clean(key)
            changed = changes(before, p.host_docker.snapshot())
    except InfraError as exc:
        if sq.quality_control_docker:
            stayed = [*stayed, f"Docker cleanup not finished: {exc}"]
    return ([f"Docker changed during the run: {', '.join(changed)}"] if changed else []) + stayed


def _carry(p: Ports, repo: str, exc: BaseException, notes: list[str]) -> None:
    """No Stop will carry the notes: the error's own message does, or a warning when the CLI prints no such message."""
    if not notes:
        return
    if isinstance(exc, (InfraError, SquadError)):
        exc.args = (_joined(str(exc), notes),)
    else:
        p.warnings.warn(f"{repo}: {'; '.join(notes)}")


def _rows_of_develop(p: Ports, repo: str, sha: str, rows: list[dict]) -> list[dict]:
    """`rows`, or none when develop is no longer the `sha` they were checked on (or cannot be read): a merge that
    came during the run was not checked. Raises nothing: the run's own exception goes on."""
    try:
        return rows if p.git.hub_sha(repo) == sha else []
    except Exception as exc:
        p.warnings.warn(f"{repo}: develop not read after the run, no feature set to done: {exc}")
        return []


def run(p: Ports, sq: Squad, repo: str) -> Stop:
    key = _chore_key(p.board, repo)
    # Task 1 reopens the feature of a failed-criterion bug, so features_since would skip it.
    open_bugs = open_qc_bugs(p.board, repo)
    if open_bugs:
        raise SquadError(f"{repo}: quality-control bug(s) still open: {', '.join(open_bugs)}. "
                         "Run them, then quality-control again")
    if not p.git.has_hub(repo):
        raise SquadError(f"{repo}: no hub {sq.base_branch}")
    p.plan.push_base(repo)
    sha = p.git.hub_sha(repo)
    unreleased = unreleased_tasks(p, sq, repo)
    features = features_since(p, repo, unreleased)
    written = [row for feature in features for row in criteria_for(feature, p.docs.read)]
    criteria = merge_equal(written)
    if not criteria:
        if unreleased:
            items = p.board.call("list", "--repo", repo)
            by_key = {i["key"]: i for i in items}
            parents = []
            for task in unreleased:
                parent = owner_of(task, by_key)
                label = f"{parent} ({p.board.show(parent).get('status')})" if parent else "none"
                if label not in parents:
                    parents.append(label)
            raise SquadError(f"{repo}: {len(unreleased)} task(s) merged since the last release but no criteria to "
                             f"check: {', '.join(t['key'] for t in unreleased)}. "
                             f"Each needs a feature in review, in QC or done with a spec or plan: {', '.join(parents)}")
    # Held for the whole run: `status` sees the chore as live, not orphaned, and a second command cannot touch this
    # one's container, scratch folder or run files.
    handle = p.locks.lock_live(f"live-{key}")
    if handle is None:
        raise SquadError(f"{repo}: a quality control of this repo is already running; wait for its stop line")
    try:
        rows = []
        try:
            start(p, features)
            stop, rows, notes = _check(p, sq, repo, key, sha, criteria)
        finally:
            # Before the bugs: each one takes its feature back to `in_progress`.
            settle(p, written, _rows_of_develop(p, repo, sha, rows))
        if stop:
            return stop
        try:
            return _stop(p, repo, key, criteria, rows, _stand_in_notes(rows) + notes)
        except BaseException as exc:
            _carry(p, repo, exc, notes)
            raise
    finally:
        p.locks.unlock(handle)


def _check(p: Ports, sq: Squad, repo: str, key: str, sha: str,
           criteria: list[dict]) -> tuple[Stop | None, list[dict], list[str]]:
    """The run itself, under the chore's live lock: (None, the rows of its finished report, notes), or the Stop of a
    run that ended without one and no rows."""
    p.reports.make_run_folder(key)
    carried, check_ids = _previous(p, sq, key, criteria, sha)
    p.reports.write_criteria(key, [r for r in criteria if r["id"] in check_ids])
    if not check_ids:
        # F8: everything carries over; no agent run, just refresh the sha. A cut-off run's rows may hold a FAIL.
        rows = sorted(carried, key=lambda r: [c["id"] for c in criteria].index(r["id"]))
        p.reports.write_report(key, _render_report(sha, rows))
        return None, rows, []
    before, notes = {}, []
    try:
        try:
            # Show the preparation on the board before the Docker clean, and end done in every case.
            p.board.move_stage(key, "running")
            if sq.quality_control_docker:
                # What a killed run left goes first. Before the report goes: it raises when Docker is away.
                p.containers.remove_group(key)
                notes = p.host_docker.clean(key)   # with the previous run's record
                p.host_docker.record(key)
                before = p.host_docker.snapshot()
            # The cited specs and plans (the `source` before its last `:`) and a board snapshot, for the agent to read.
            cited = sorted({row["source"].rpartition(":")[0] or row["source"]
                            for row in criteria if row["id"] in check_ids and row.get("source")})
            p.reports.copy_context(key, cited)
            p.reports.snapshot_board(key)
            # F1: the previous report must not survive into this run (carried rows are already read above). Only now: a
            # failure before the agent keeps it.
            p.reports.remove_report(key)
            rows, kept = None, None
            try:
                p.signs.progress(key, _progress(p, key, criteria, check_ids, carried))
                # The container is created from the browser image, not the base one (F-68); "docker-cli" also gives it
                # the host's Docker, which only this role may get.
                extra = ("browser", "docker-cli") if sq.quality_control_docker else ("browser",)
                outcome = p.agents.agent_run(
                    key, kind="rev", role=ROLE, level="high", finish=False, extra=extra,
                    fresh=lambda h, m, e: h.build_cmd(f"/runs/{key}/criteria.md", ROLE, m, e)) or p.agents.collect(key)
                if outcome.kind == "ok" and p.reports.has_report(key):
                    rows = _merged_rows(criteria, p.reports.rows(key), carried)
                    p.reports.write_report(key, _render_report(sha, rows))
                else:
                    kept = _keep_partial(p, key, sha, criteria, check_ids, carried)
            except BaseException:
                _keep_partial_or_remove(p, key, sha, criteria, check_ids, carried)
                raise
            finally:
                # only after the rewrite: a dead daemon cannot leave the agent's raw file trusted
                notes = _leave_docker(p, sq, key, before, notes)
            kept_notes = [kept] if kept else []
            if outcome.kind != "ok":
                return Stop(key, outcome.kind, _joined(outcome.detail, kept_notes + notes)), [], []
            if rows is None:
                return Stop(key, "blocked",
                            _joined("quality control agent wrote no acceptance.md", kept_notes + notes)), [], []
            return None, rows, notes
        finally:
            # Fix round 2: always end done (never back to `before`, e.g. ready, which next_tasks would list);
            # _chore_key/reports find the chore whatever its stage.
            p.board.move_stage(key, "done")
    except BaseException as exc:
        _carry(p, repo, exc, notes)
        raise


def _bug_files(board: Board, crit: dict, row: dict) -> list[dict] | None:
    """The bug Files of a FAIL row: those of each feature the criterion stands for, without repeats."""
    files, seen = [], set()
    for feature in _features(crit):
        for f in bug_files(board, feature, row) or []:
            path = f["path"] if isinstance(f, dict) else str(f)
            if path not in seen:
                seen.add(path)
                files.append(f)
    return files or None


def _stop(p: Ports, repo: str, key: str, criteria: list[dict], rows: list[dict], notes: list[str]) -> Stop:
    """The Stop of a finished report: a bug for each FAIL row, the notes after what it says already."""
    by_id = {crit["id"]: crit for crit in criteria}
    failed = [r for r in rows if r["result"] == "FAIL"]
    cannot = [r for r in rows if r["result"] == "CANNOT_CHECK" and not r.get("accepted")]
    if failed:
        detail_parts = []
        for row in failed:
            # F11: Files come from the owning plan task only; none found -> `needs plan` below.
            files = _bug_files(p.board, by_id.get(row["id"], {"feature": row["id"].rsplit(".", 1)[0]}), row)
            bug = create_bug(p.board, repo, row, files)
            if files:
                sync_bug_files(p.board, bug, files)
                detail_parts.append(f"{row['id']} -> {bug}")
            else:
                detail_parts.append(f"{row['id']} needs plan")
        ids = ", ".join(r["id"] for r in failed)
        return Stop(key, "failed", _joined(f"{ids}: " + "; ".join(detail_parts), notes))
    if cannot:
        detail = ", ".join(f"{r['id']}: {r.get('evidence', '')}" for r in cannot)
        return Stop(key, "cannot_check", _joined(detail, notes))
    return Stop(key, "passed", _joined("", notes))
