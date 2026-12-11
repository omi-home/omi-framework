"""The run/fix pipeline: dispatch -> gate -> review (medium or high risk) -> merge queue, with fix rounds, until a stop point.

A pipeline ends only at a stop of spec 6.9. Gate failures and rebase conflicts go back to the engineer without
waking main, until max_attempts. Whichever process pops an item from the merge queue merges it and leaves the
result in the item's state.json (`merge_result`) for the process that owns the item.
"""
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass

from .shared.adapters.harness import registry
from . import release
from .plan.use_cases.sync import sync as plan_sync
from .agents.domain.report import Outcome, parse_report
from .agents.use_cases import dispatch as dispatch_use
from .agents.use_cases.collect import collect as agents_collect
from .agents.use_cases.agent_run import agent_run as agents_agent_run
from .agents.use_cases.dispatch import last_run as agents_last_run, resume as agents_resume
from .agents.use_cases.slots import claim as slots_claim, release as slots_release, release_held as slots_release_held
from .entry import wiring
from .shared.adapters.docker import images as docker_images
from .shared.adapters.docker import volumes as docker_volumes
from .shared.adapters.docker.containers import DockerContainers
from .shared.domain import naming as docker_naming
from .shared.adapters.board_client import BoardClient
from .shared.adapters.git import Git
from .shared.adapters.settings_file import repo_of
from .shared.domain.errors import InfraError, SquadError
from .shared.domain.squad import Squad, covers, verify_entries
from .shared.adapters.container_jobs import ContainerJobs
from .shared.adapters.run_state import RunState
from .shared.domain.kinds import TASK_KINDS
from .shared.domain.paths import hub_path, runs_dir

POLL_SECONDS = 10
ACTIVE = ("running", "fixing", "gate", "review", "merging")
# stops that park the item; conflict/gate_fail only come from a `merge` of an item main queued from `waiting`
WAIT_FOR_MAIN = ("findings", "needs_decision", "blocked", "max_attempts", "infra", "conflict", "gate_fail", "stalled",
                 "scope")
FINDING = re.compile(r"^[-*]?\s*`?(\S+):L(\d+)(?:-L?\d+)?: (?:🔴 |🟡 |🔵 |❓ )?(?:bug|risk|nit|q): ", re.M)
# A re-review's "Previous findings" section restates old findings (often as fixed); it runs to the next `#` heading.
HEADING = re.compile(r"^\s*#+\s")
PREVIOUS = re.compile(r"^\s*(?:#+\s*|\*\*\s*)Previous findings", re.I)
KEEP = ("report.md", "review.md", "summary.md", "state.json", "acceptance.md", "criteria.md")


@dataclass
class Stop:
    key: str
    kind: str     # merged | blocked | needs_decision | findings | max_attempts | infra | refused | sync | quota
    #               | conflict | gate_fail | suite_fail | stalled | scope
    detail: str
    sync: "Stop | None" = None   # a `sync` stop riding on a `merged` one (a refused per-merge host sync)


def needs_main(stop: Stop) -> bool:
    return stop.kind != "merged"


def _slug(path: str) -> str:
    return path.replace("/", "--") or "root"


def _write(sq: Squad, key: str, name: str, text: str) -> str:
    """A message file in runs/<KEY>/; returns its container path."""
    (runs_dir(sq, key) / name).write_text(text, encoding="utf-8", newline="\n")
    return f"/runs/{key}/{name}"


def _numbered(sq: Squad, key: str, prefix: str) -> str:
    folder = runs_dir(sq, key)
    n = 1
    while (folder / f"{prefix}-{n}.md").exists():
        n += 1
    return f"{prefix}-{n}.md"


def _verify_commands(sq: Squad, repo: str, files: list[str] | None = None) -> tuple[list[tuple[str, str]], list[str]]:
    """(selected (app path, command) pairs, skipped commands) for every app inside the repo; `files` (the task's)
    keeps only the commands covering one of them, None keeps all."""
    selected, skipped = [], []
    for app in sq.apps:
        if repo_of(sq.root, app["path"]) != repo:
            continue
        for cmd, paths in verify_entries(app):
            if files is None or covers(app["path"], repo, paths, files):
                selected.append((app["path"], cmd))
            else:
                skipped.append(cmd)
    return selected, skipped


# ---- gate ---------------------------------------------------------------------------------------------------

def gate(sq: Squad, board: BoardClient, key: str) -> tuple[bool, str, list[str]]:
    """Scope, each app's verify, omi-check, in the task's gate container. Returns (ok, text for the engineer when
    not ok, paths outside Files — empty when scope passed)."""
    board.move_stage(key, "gate")
    item = board.show(key)
    repo = item["repo"] or ""
    folder = runs_dir(sq, key)
    slot = slots_claim(wiring.agents_ports(sq, board), sq, "gate", key)
    results = []
    try:
        name = DockerContainers(sq).ensure(key, "gate", home=None, work=False)
        jobs = ContainerJobs(sq, DockerContainers(sq))
        prepared = jobs.prepare_slot(name, repo, key)
        scope = jobs.job(name, "gate_job", "scope", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                         "--base", sq.base_branch, "--files", *[f["path"] for f in item["files"]])
        if not scope["ok"]:
            text = ("The gate refused the change: these files are outside the task's Files list:\n"
                    + "\n".join(f"- {p}" for p in scope["outside"])
                    + "\n\nUndo those changes (or move them out of this task) and commit.")
            results.append("scope: FAIL " + ", ".join(scope["outside"]))
            return False, text, list(scope["outside"])
        results.append("scope: ok")
        selected, skipped = _verify_commands(sq, repo, [f["path"] for f in item["files"]])
        results.extend(f"skipped: {cmd}" for cmd in skipped)
        checks = [(f"gate-{_slug(app)}-{i}.log", f"/ws/{app}", cmd) for i, (app, cmd) in enumerate(selected, start=1)]
        checks.append(("gate-omi-check.log", "/ws", "python3 /opt/omi/skills/scripts/omi-check.py --root /ws"))
        for log, cwd, cmd in checks:
            done = jobs.job(name, "gate_job", "verify", "--cwd", cwd, "--log", f"/runs/{key}/{log}", "--", cmd)
            results.append(f"{cmd}: {'ok' if done['ok'] else 'FAIL exit ' + str(done['exit'])}\n{done['tail']}")
            if not done["ok"]:
                return False, (f"The gate failed: `{cmd}` exited {done['exit']} (full log /runs/{key}/{log}).\n\n"
                               f"Last lines:\n```\n{done['tail']}\n```\n\nFix it and commit."), []
        state = RunState(sq).load(key)
        state["gated_sha"] = prepared["head_sha"]
        RunState(sq).save(key, state)
        return True, "", []
    finally:
        _stop_gate(sq, key)
        slots_release(wiring.agents_ports(sq, board), sq, slot)
        with (folder / "summary.md").open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n## Gate\n\n" + "\n".join(results) + "\n")


# ---- review -------------------------------------------------------------------------------------------------

def review(sq: Squad, board: BoardClient, key: str) -> Stop | None:
    item = board.show(key)
    if item["risk"] not in ("medium", "high"):
        return None
    board.move_stage(key, "review")
    state = RunState(sq).load(key)
    folder = runs_dir(sq, key)
    previous = folder / "review.md"
    # Nothing committed since the last review (`gate` on an item stopped at findings): review the whole diff again.
    again = bool(state["reviewer_session"] and state["reviewed_sha"] and state["reviewed_sha"] != state["gated_sha"])
    if previous.exists():
        shutil.copy2(previous, folder / "review-previous.md")
        previous.unlink()
    logs = sorted(p.name for p in folder.glob("gate-*.log"))

    def text(since: bool) -> str:
        diff = f"git diff {state['reviewed_sha']}..HEAD" if since else f"git diff origin/{sq.base_branch}...HEAD"
        lines = [f"# Review request: {key} {item['title']}", "",
                 f"Repository: /ws/{item['repo']} (branch task/{key} checked out)",
                 f"Diff to review: `{diff}`" + (" (changes since your last review)" if since else ""),
                 f"Task packet: /runs/{key}/task.md",
                 "Gate logs (tests already ran; do not re-run them): "
                 + (", ".join(f"/runs/{key}/{n}" for n in logs) or "none"), ""]
        if again:
            lines += [f"Your previous findings: /runs/{key}/review-previous.md. Mark each as fixed or still open "
                      "in a `## Previous findings` section last in the file, and repeat each still-open one as a "
                      "finding line outside it: inside that section, only lines restating a previous finding are "
                      "ignored.", ""]
        lines += [f"Write /runs/{key}/review.md in the review skill's quick format, one finding per line:",
                  "`<file>:L<a>[-<b>]: <bug|risk|nit|q>: <text>`, or `No findings.`"]
        return "\n".join(lines) + "\n"
    request = _write(sq, key, "review-request.md", text(again))
    # A re-review that cannot resume its session runs fresh: that reviewer never saw the earlier diff.
    full = _write(sq, key, "review-request-full.md", text(False)) if again else None
    stop = _run_reviewer(sq, board, key, request, state["reviewer_session"] if again else None,
                         level=item["risk"], full=full)
    state = RunState(sq).load(key)
    if (folder / "review.md").exists():
        state["reviewed_sha"] = state["gated_sha"]
    else:   # infra or quota stop: the session may be gone and nothing was reviewed, so the next review starts fresh
        state["reviewed_sha"] = state["reviewer_session"] = state["reviewer_session_harness"] = None
    RunState(sq).save(key, state)
    return stop


def has_findings(text: str, previous: str = "") -> bool:
    """A finding line, except one inside the "Previous findings" section (its heading to the next `#` heading)
    whose file and start line match a finding of the previous review."""
    old = {m.groups() for m in FINDING.finditer(previous)}
    inside = False
    for line in text.splitlines():
        if HEADING.match(line) or PREVIOUS.match(line):
            inside = bool(PREVIOUS.match(line))
        found = FINDING.match(line)
        if found and not (inside and found.groups() in old):
            return True
    return False


def _run_reviewer(sq: Squad, board: BoardClient, key: str, request: str, session: str | None,
                  level: str | None = None, full: str | None = None) -> Stop | None:
    """Run (or resume) a reviewer of `level` (default the item's) on a request file; a Stop when review.md has
    findings or is missing. A session the picked profile cannot go on with, or one that is gone, runs fresh on
    `full` (the whole diff's request) when given. A resumed review tries the last reviewer's profile first."""
    last = (agents_last_run(sq, key, "reviewer") or {}) if session else {}
    kept = RunState(sq).load(key)["reviewer_session_harness"]
    outcome = agents_agent_run(wiring.agents_ports(sq, board), sq, key, kind="rev", role="reviewer", level=level, finish=False,
                             prefer=last.get("profile"),
                             fresh=lambda h, model, effort: h.build_cmd(full or request, "reviewer", model, effort),
                             session={"id": session, "message": request, "model": last.get("model"),
                                      "harness": kept} if session
                             else None) or agents_collect(wiring.agents_ports(sq, board), sq, key)
    if outcome.kind != "ok":
        return Stop(key, outcome.kind, outcome.detail)
    written = runs_dir(sq, key) / "review.md"
    if not written.exists():
        return Stop(key, "blocked", "reviewer wrote no review.md")
    before = written.with_name("review-previous.md")
    if has_findings(written.read_text(encoding="utf-8"), before.read_text(encoding="utf-8") if before.exists() else ""):
        return Stop(key, "findings", f"runs/{key}/review.md")
    return None


def review_plan(sq: Squad, board: BoardClient, plan_rel: str) -> Stop | None:
    """Spec 6.7 step 7: one quick review of the whole plan's diff, from develop at `init` to develop now."""
    tasks = board.tasks_of_plan(plan_rel)
    if not tasks or not tasks[0]["parent"]:
        raise SquadError(f"{plan_rel}: no imported tasks; import the plan with omi-board first")
    key, repo = tasks[0]["parent"], tasks[0]["repo"] or ""
    start = RunState(sq).load(key)["base_sha"]
    if not start:
        raise SquadError(f"{plan_rel}: no start point recorded; run 'omi_squad.py init {plan_rel}' first")
    docker_volumes.remove_group(sq, key)   # a stale group of an earlier interrupted review-plan goes first
    folder = runs_dir(sq, key)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "review.md").unlink(missing_ok=True)
    shutil.copy2(sq.root / plan_rel, folder / "plan.md")   # the plan lives in the workspace, not in the repo
    request = _write(sq, key, "review-request.md", "\n".join([
        f"# Plan review: {plan_rel}", "",
        f"Repository: /ws/{repo}. Review the whole plan's change: `git diff {start}..origin/{sq.base_branch}`.",
        f"The plan: /runs/{key}/plan.md.",
        f"Every task passed its gate and the full suite passes on {sq.base_branch}: look for what crosses tasks.", "",
        f"Write /runs/{key}/review.md in the review skill's quick format, one finding per line:",
        "`<file>:L<a>[-<b>]: <bug|risk|nit|q>: <text>`, or `No findings.`"]) + "\n")
    try:
        ok, suite = release.full_suite(sq, repo, owner=key)   # the gates ran only the commands their tasks touched
        if not ok:
            return Stop(key, "suite_fail", f"{key}: full suite fails on develop:\n{suite}")
        return _run_reviewer(sq, board, key, request, None, level="high")
    finally:
        docker_volumes.remove_group(sq, key)   # the plan's own group: nothing waits on it


# ---- merge --------------------------------------------------------------------------------------------------

def _set_result(sq: Squad, key: str, kind: str, detail: str, before_sha: str | None = None,
                sync: Stop | None = None) -> None:
    state = RunState(sq).load(key)
    state["merge_result"] = {"kind": kind, "detail": detail,
                             **({"before_sha": before_sha} if before_sha else {}),
                             **({"sync": {"key": sync.key, "kind": sync.kind, "detail": sync.detail}}
                                if sync else {})}
    RunState(sq).save(key, state)


def _stop_gate(sq: Squad, key: str) -> None:
    DockerContainers(sq).stop(docker_naming.container_name(sq, key, "gate"))


def _cleanup(sq: Squad, board: BoardClient, key: str, note: str = "after the merge") -> None:
    """After a merge, or for a task closed by hand at `done`: sessions' transcripts, the task's containers
    and work volume, the run's temporary files. A cleanup failure is logged in summary.md, never raised:
    the merge (or the finished run that called `_finish`) must not turn into a stop for it."""
    try:
        state = RunState(sq).load(key)
        for role, home in (("engineer", "eng"), ("reviewer", "rev")):
            if state[f"{role}_session"]:   # the session's harness keeps its transcript
                h = registry.adapter(state[f"{role}_session_harness"])
                DockerContainers(sq).on_home(home, ["sh", "-c", f"rm -f {h.transcript_glob(state[f'{role}_session'])}"], h.NAME)
        docker_volumes.remove_group(sq, key)
        folder = runs_dir(sq, key)
        for path in folder.iterdir() if folder.exists() else ():
            if path.name not in KEEP:
                shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
    except InfraError as exc:
        folder = runs_dir(sq, key)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "summary.md").open("a", encoding="utf-8", newline="\n") as f:
            f.write(f"\n## Cleanup\n\nfailed {note} (clean removes what is left): {exc}\n")


def merge_one(sq: Squad, board: BoardClient, key: str) -> Stop | None:
    """Rebase on develop, re-gate unless nothing changed, fast-forward develop. Result also goes to state.json.
    A conflict or failed re-gate returns Stop `conflict`/`gate_fail`; a pipeline waiting on the item sends it
    back to the engineer instead (`_merge` reads state.json)."""
    board.move_stage(key, "merging")
    item = board.show(key)
    repo = item["repo"] or ""
    state = RunState(sq).load(key)
    jobs = ContainerJobs(sq, DockerContainers(sq))
    slot = slots_claim(wiring.agents_ports(sq, board), sq, "gate", key)
    try:
        name = DockerContainers(sq).ensure(key, "gate", home=None, work=False)
        jobs.prepare_slot(name, repo, key)
        rebased = jobs.job(name, "gate_job", "rebase", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                           "--base", sq.base_branch)
        if not rebased["ok"]:
            log = DockerContainers(sq).exec_(name, ["git", "log", "--oneline", f"{state['base_sha']}..origin/{sq.base_branch}"],
                               workdir=f"/ws/{repo}", check=False).stdout.strip()
            text = ("Rebasing your branch on the latest develop conflicts in:\n"
                    + "\n".join(f"- {p}" for p in rebased["conflicts"])
                    + f"\n\nNew commits on develop since your branch started:\n```\n{log or '(see git log)'}\n```\n\n"
                    f"Fetch, rebase task/{key} on origin/{sq.base_branch}, resolve the conflicts and commit.")
            board.queue("done", key)
            _set_result(sq, key, "conflict", text)
            return Stop(key, "conflict", text)
    finally:
        _stop_gate(sq, key)
        slots_release(wiring.agents_ports(sq, board), sq, slot)
    # Develop before this ff: the whole rebased task is `<before>..<develop_sha>` (quality diffs the
    # range, not just the tip commit). Read it on the host hub before the ff moves develop (the gate
    # container is already stopped above, so no exec_ there).
    before_sha = Git().run(hub_path(sq, repo), "rev-parse", f"refs/heads/{sq.base_branch}", check=False)
    before_sha = before_sha if len(before_sha) == 40 else None
    if not (rebased["noop"] and state["gated_sha"] == rebased["head_sha"]):
        ok, text, _ = gate(sq, board, key)
        board.move_stage(key, "merging")
        if not ok:
            board.queue("done", key)
            _set_result(sq, key, "gate_fail", text)
            return Stop(key, "gate_fail", text)
    slot = slots_claim(wiring.agents_ports(sq, board), sq, "gate", key)
    try:
        name = DockerContainers(sq).ensure(key, "gate", home=None, work=False)
        done = jobs.job(name, "gate_job", "ff", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                        "--base", sq.base_branch)
        if not done["ok"]:
            board.queue("requeue", key)   # develop moved since the rebase: try again from the end of the queue
            return None
        board.queue("done", key)
        board.unlock(key)
        board.finding("resolve", "--item", key)
        board.move_stage(key, "done")
    finally:
        _stop_gate(sq, key)
        slots_release(wiring.agents_ports(sq, board), sq, slot)
    _cleanup(sq, board, key)   # the merge has landed: a cleanup failure is logged there, never a stop
    # The host follows every merge at once, not only at idle: overlapping runs would otherwise leave it behind
    # the hub for as long as they overlap. A refused sync (uncommitted changes, not a fast-forward) is a `sync`
    # stop for main, carried in state.json with the merge that could not sync; the merge itself already landed.
    stop = Stop(key, "merged", done["develop_sha"])
    try:
        plan_sync(wiring.plan_ports(sq, board), sq, repo)
    except SquadError as exc:
        stop.sync = Stop(repo, "sync", str(exc))
    _set_result(sq, key, "merged", done["develop_sha"], before_sha, sync=stop.sync)
    return stop


def _os_lock(sq: Squad, name: str = "merge"):
    """(handle, acquired) for `.omi/squad/<name>.lock`: an OS flock (msvcrt.locking on Windows), non-blocking.

    The OS frees it when the holder dies."""
    path = sq.root / ".omi" / "squad" / f"{name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None, False
    return handle, True


def _os_unlock(handle) -> None:
    if handle is None:
        return
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def drain_queue(sq: Squad, board: BoardClient, all_merged: bool = False) -> list[Stop]:
    """Merge every queued key. No pipeline waits on a key main queued from `waiting`: whoever drains it, its
    non-merged stop (conflict or failed re-gate included, under its own kind, so the next `fix` counts as an
    attempt) parks it again. Every other key belongs to a `run` that reads its result from state.json.
    Returns the stops of hand-queued keys and of the dead-drainer rows requeued below; with `all_merged`
    (the `merge` recovery, whose caller has no pipeline behind it) also every `merged` stop, so `merge`
    reports every key it merges, including one a killed run left queued.

    Holds `.omi/squad/merge.lock` (an OS lock the OS frees when this process dies) for the whole drain, so
    two live drainers never merge at once: the second returns `[]`, as when `queue next` returns None. With
    the lock held, a row still at `merging` belongs to a dead drainer: requeue it (and log it) first.
    A requeued key's failed merge parks only when no run owns it any more: `_merge` holds
    `owner-<key>.lock` while it waits, so a drainer that can take that lock itself (then releases it)
    knows the owner is gone; a live owner handles its own conflict through state.json.
    shortcut: one merge lock per workspace, enough while one host runs the squad."""
    handle, held = _os_lock(sq)
    if not held:
        return []
    try:
        stops = []
        merging = [r for r in board.queue("list") if r["state"] == "merging"]
        requeued = {r["key"] for r in merging}
        for row in merging:
            key = row["key"]
            # A drainer killed inside merge_one also left its claimed gate slot (and gate container) behind:
            # stage merging is active, so slots._stale never frees that lock and merge_one would wait on it
            # forever. Release every gate slot naming this key and stop its gate container first.
            slots_release_held(wiring.agents_ports(sq, board), sq, "gate", key)
            _stop_gate(sq, key)
            board.queue("requeue", key)
            folder = runs_dir(sq, key)
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / "summary.md").open("a", encoding="utf-8", newline="\n") as f:
                f.write("\nrequeued after an interrupted merge\n")
        while (popped := board.queue("next")) is not None:
            key = popped["key"]
            state = RunState(sq).load(key)
            # remembered in state.json: after a lost fast-forward race the requeued key comes back at `merging`
            hand_queued = state.get("hand_queued") or board.show(key)["stage"] == "waiting"
            if hand_queued and not state.get("hand_queued"):
                state["hand_queued"] = True
                RunState(sq).save(key, state)
            # Probed before merge_one (which writes merge_result): a live owner is still inside `_merge`
            # holding `owner-<key>.lock` at this point; after the write it may release the lock and start
            # its fix round before this drainer looks, which would park a key the owner is handling.
            parks = hand_queued
            if key in requeued and not parks:
                owner, taken = _os_lock(sq, f"owner-{key}")
                if taken:
                    _os_unlock(owner)
                    parks = True
            try:
                stop = merge_one(sq, board, key)
            except (InfraError, SquadError) as exc:
                board.queue("done", key)   # never leave the queue blocked behind a broken item
                _set_result(sq, key, "infra", str(exc))
                stop = Stop(key, "infra", str(exc))
            if stop and stop.kind != "merged" and parks:
                stop = _stop(sq, board, key, stop)
            elif stop and hand_queued:
                _clear_hand_queued(sq, key)
            # Reported: hand-queued and parked stops, a requeued key's merged stop (its recovery reports
            # it), and every merged stop under `all_merged`. A live owner's failed requeued merge is not
            # reported: the owner reads it from state.json and handles it.
            if stop and (parks or (key in requeued and stop.kind == "merged")
                         or (all_merged and stop.kind == "merged")):
                stops.append(stop)
        return stops
    finally:
        _os_unlock(handle)


def _clear_hand_queued(sq: Squad, key: str) -> None:
    state = RunState(sq).load(key)
    if state.pop("hand_queued", None) is not None:
        RunState(sq).save(key, state)


def _merge(sq: Squad, board: BoardClient, key: str) -> dict:
    """Queue the item, help drain the queue, and wait until the item's merge result appears."""
    state = RunState(sq).load(key)
    state.pop("merge_result", None)
    state.pop("hand_queued", None)   # a stale flag from a killed `merge`: this run owns the key
    RunState(sq).save(key, state)
    # Held until this returns: a later drainer that requeues this key parks its failure only when it can
    # take this lock itself, i.e. this owner is gone (the OS frees the lock when the owner dies).
    # Another live `_merge` of the same key would be a bug upstream; its untaken lock makes its own
    # later failure look ownerless, which parks like a dead owner's.
    handle, _ = _os_lock(sq, f"owner-{key}")
    try:
        board.queue("add", key)
        while True:
            drain_queue(sq, board)
            result = RunState(sq).load(key).get("merge_result")
            if result:
                return result
            time.sleep(POLL_SECONDS)
    finally:
        _os_unlock(handle)


# ---- fix rounds and the pipeline ----------------------------------------------------------------------------

def _outcome_stop(key: str, outcome: Outcome) -> Stop | None:
    return None if outcome.kind == "ok" else Stop(key, outcome.kind, outcome.detail)


def _nudge_no_report(sq: Squad, board: BoardClient, key: str, stop: Stop | None) -> Stop | None:
    """One free resume asking the engineer to write its missing report. A second miss in the same round is
    the blocked stop for main (`engineer wrote no valid report.md`), as before the nudge existed."""
    if stop is None or stop.kind != "no_report":
        return stop
    folder = runs_dir(sq, key)
    folder.mkdir(parents=True, exist_ok=True)
    message = _write(sq, key, "report-nudge.md",
                     f"Your run ended without /runs/{key}/report.md. Do not change code unless the task is "
                     f"unfinished; write the report in the format task.md gives, then finish.\n")
    # summary.md is rewritten wholesale by the next valid report's collect: count the nudge in state now,
    # and `pipeline` appends the "report nudge" line next to the retry line once the round is over.
    state = RunState(sq).load(key)
    state["report_nudges"] = state.get("report_nudges", 0) + 1
    RunState(sq).save(key, state)
    second = fix_round(sq, board, key, message, count=False)
    if second is None:
        return None
    if second.kind == "no_report":
        board.move_status(key, "blocked")
        return Stop(key, "blocked", "engineer wrote no valid report.md")
    return second


def _max_attempts(key: str, attempts: int, limit: int) -> Stop:
    return Stop(key, "max_attempts",
                f"attempts {attempts}/{limit}: retry with 'omi_squad.py fix {key} <file> --retry'")


def fix_round(sq: Squad, board: BoardClient, key: str, message_file: str, count: bool = True) -> Stop | None:
    state = RunState(sq).load(key)
    if count and state["attempts"] >= sq.max_attempts:
        # A refused round is not an attempt: no count, no resume (main retries explicitly with --retry).
        board.move_status(key, "blocked")
        board.finding("release", "--item", key)
        return _max_attempts(key, state["attempts"], sq.max_attempts)
    if count:
        state["attempts"] += 1
        RunState(sq).save(key, state)
    try:
        board.move_stage(key, "fixing")
        stop = _outcome_stop(key, agents_resume(wiring.agents_ports(sq, board), sq, key, message_file))
    except InfraError:
        if count:   # an infra failure raised before any outcome is no more an attempt than an infra stop
            state = RunState(sq).load(key)
            state["attempts"] -= 1
            RunState(sq).save(key, state)
        raise
    if count and stop and stop.kind in ("quota", "infra"):   # a usage limit / infra failure is never an attempt
        state = RunState(sq).load(key)
        state["attempts"] -= 1
        RunState(sq).save(key, state)
    return stop


def _stop(sq: Squad, board: BoardClient, key: str, stop: Stop) -> Stop:
    """Record the stop; one where main must act parks the item at stage `waiting`, remembering where it was."""
    state = RunState(sq).load(key)
    state["last_stop"] = stop.kind
    state.pop("hand_queued", None)   # parked again: a later hand `queue add` sets it anew
    started = any(runs_dir(sq, key).glob("run-*.json"))
    # an infra stop before any run is freed back to ready by `_safe`: no park, no stale stage_before_wait
    parks = stop.kind in WAIT_FOR_MAIN and (started or stop.kind != "infra")
    stage = board.show(key)["stage"] if parks else None
    if stage and stage != "waiting":   # a stop of a still-waiting item (max_attempts in `fix`) keeps the first
        state["stage_before_wait"] = stage
    RunState(sq).save(key, state)
    if stage and stage != "waiting":
        board.move_stage(key, "waiting")
    return stop


def stage_before_wait(sq: Squad, item: dict) -> str | None:
    """The item's stage, or for a waiting item the stage it stopped at."""
    if item["stage"] == "waiting":
        return RunState(sq).load(item["key"]).get("stage_before_wait")
    return item["stage"]


def _scope_stop(sq: Squad, key: str, outside: list[str]) -> Stop:
    """The change is outside Files: stop for main (not an attempt), naming the paths and the engineer's reason
    from its report's Ruling lines that name one of them whole (`none` when it gave none)."""
    try:
        report_text = (runs_dir(sq, key) / "report.md").read_text(encoding="utf-8")
    except OSError:
        report_text = ""
    report = parse_report(report_text)
    reasons = [r for r in report["rulings"]
               if any(re.search(rf"(?<![\w./-]){re.escape(p)}(?![\w/-])", r) for p in outside)]
    reason = "; ".join(reasons) if reasons else "none"
    return Stop(key, "scope", f"{', '.join(outside)}; engineer's reason: {reason}")


def pipeline(sq: Squad, board: BoardClient, key: str, start: str = "dispatch", profile: str | None = None,
             model: str | None = None, effort: str | None = None, message_file: str | None = None,
             retry: bool = False) -> Stop:
    reset = None
    nudges_before = RunState(sq).load(key).get("report_nudges", 0)
    if start == "fix" and retry:
        # Main's explicit decision at the attempt limit: the counter restarts, the session, the branch
        # and the file locks stay. Outside the limit `--retry` resets nothing, whatever the last stop was.
        state = RunState(sq).load(key)
        if state["attempts"] >= sq.max_attempts:
            reset = state["attempts"]
            # Recorded in state (survives summary.md rewrites) at reset time, so even a round that errors out
            # (InfraError from resume) leaves its trace; the summary line lands once at the end (see _log_retry).
            state["retries"] = [*state.get("retries", []), reset]
            state["attempts"] = 0
            RunState(sq).save(key, state)
            board.move_status(key, "in_progress")
    if start == "review":
        stop = None   # the gate already passed (manual `gate`): no dispatch, no second gate
    elif start == "fix":
        # Answering a question is not a failed round; fixing findings is.
        counted = RunState(sq).load(key).get("last_stop") not in ("needs_decision", "blocked")
        stop = _nudge_no_report(sq, board, key, fix_round(sq, board, key, message_file, count=counted))
    elif start == "dispatch" and RunState(sq).load(key).get("last_stop") == "max_attempts" \
            and RunState(sq).load(key)["attempts"] >= sq.max_attempts:
        attempts = RunState(sq).load(key)["attempts"]
        stop = _max_attempts(key, attempts, sq.max_attempts)
    else:
        stop = _nudge_no_report(sq, board, key,
                                 _outcome_stop(key, dispatch_use.dispatch(wiring.agents_ports(sq, board), sq, key, profile, model, effort)))

    def done(stop: Stop) -> Stop:
        _log_retry(sq, key, reset)
        _log_nudge(sq, key, nudges_before)
        return _stop(sq, board, key, stop)

    if stop:
        return done(stop)
    gated = start == "review"
    while True:
        ok, text, outside = (True, "", []) if gated else gate(sq, board, key)
        gated = False
        if not ok:
            if outside:   # outside Files: main decides (extend Files, or undo) — never a counted round
                return done(_scope_stop(sq, key, outside))
            stop = _nudge_no_report(sq, board, key,
                                     fix_round(sq, board, key, _write(sq, key, _numbered(sq, key, "gate-fail"), text)))
            if stop:
                return done(stop)
            continue
        stop = review(sq, board, key)
        if stop:
            return done(stop)
        result = _merge(sq, board, key)
        if result["kind"] in ("merged", "infra"):
            merged = Stop(key, result["kind"], result["detail"])
            if result["kind"] == "merged" and result.get("sync"):   # a refused per-merge sync for main
                merged.sync = Stop(result["sync"]["key"], result["sync"]["kind"], result["sync"]["detail"])
            return done(merged)
        stop = _nudge_no_report(sq, board, key,
                                 fix_round(sq, board, key, _write(sq, key, _numbered(sq, key, "conflict"),
                                                                  result["detail"])))
        if stop:
            return done(stop)


def _log_retry(sq: Squad, key: str, reset: int | None) -> None:
    """Append the retry line to summary.md when this pipeline reset attempts. Called at every stop return
    (via `done`), after the last summary.md rewrite of the round, so the line survives a valid report's
    wholesale rewrite of summary.md; `_safe`'s finally writes it when the round errored out as well."""
    if reset is None:
        return
    folder = runs_dir(sq, key)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "summary.md").open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"\nretry: attempts reset by main (was {reset})\n")


def _log_nudge(sq: Squad, key: str, nudges_before: int) -> None:
    """Append `report nudge` to summary.md when this pipeline nudged. Called at every stop return, after the
    last summary.md rewrite of the round (a valid report's collect rewrites the file wholesale)."""
    if RunState(sq).load(key).get("report_nudges", 0) > nudges_before:
        folder = runs_dir(sq, key)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "summary.md").open("a", encoding="utf-8", newline="\n") as f:
            f.write("\nreport nudge\n")


def _free(board: BoardClient, key: str, stop: Stop) -> Stop:
    """Release the locks and put the item back to ready/todo, so a later `run` picks it up again."""
    board.unlock(key)
    board.move_stage(key, "ready")
    board.move_status(key, "todo")
    return stop


def _free_unstarted(sq: Squad, board: BoardClient, key: str, stop: Stop) -> Stop:
    """A refused/infra stop before any engineer run started (no run file): release locks, back to ready/todo."""
    if not any(runs_dir(sq, key).glob("run-*.json")):
        _free(board, key, stop)
    return stop


def _safe(sq: Squad, board: BoardClient, key: str, opts: dict) -> Stop:
    # A retry round that errors out (InfraError from resume) never reaches `done()`: its reset was recorded in
    # state at reset time, and this finally writes the summary line from that record when `done()` did not.
    # The count compare says "this run reset" without a second source; the absence check is the same guard
    # `_log_nudge`'s count gives: a line `done()` wrote is already in the file.
    retries_before = len(RunState(sq).load(key).get("retries") or [])
    try:
        stop = pipeline(sq, board, key, **opts)
    except InfraError as exc:
        stop = Stop(key, "infra", str(exc))
        if any(runs_dir(sq, key).glob("run-*.json")):   # started work waits for main, like an infra Stop
            try:
                return _stop(sq, board, key, stop)
            except InfraError:   # the board itself is down or busy: report the stop, unparked
                return stop
        return _free_unstarted(sq, board, key, stop)
    except SquadError as exc:
        return _free_unstarted(sq, board, key, Stop(key, "refused", str(exc)))
    finally:
        retries = RunState(sq).load(key).get("retries") or []
        if len(retries) > retries_before:
            line = f"retry: attempts reset by main (was {retries[-1]})"
            summary = runs_dir(sq, key) / "summary.md"
            text = summary.read_text(encoding="utf-8") if summary.exists() else ""
            if line not in text:
                _log_retry(sq, key, retries[-1])
    if stop.kind in ("infra", "refused"):
        return _free_unstarted(sq, board, key, stop)
    if stop.kind == "quota":   # every subscription resting: back to ready even mid-pipeline, `run` again later
        return _free(board, key, stop)
    return stop


def run(sq: Squad, board: BoardClient, keys: list[str], on_stop=None, **opts) -> list[Stop]:
    """One pipeline per key in parallel; returns when every one has stopped. Then sync and stop if idle.
    `on_stop(stop)` is called from the task's thread the moment it stops, one call at a time."""
    docker_images.ensure_image(sq)
    stops: dict[str, Stop] = {}
    lock = threading.Lock()

    def work(key):
        stop = _safe(sq, board, key, opts)
        with lock:
            stops[key] = stop
            if on_stop:
                on_stop(stop)

    threads = [threading.Thread(target=work, args=(k,)) for k in keys]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return _finish(sq, board, [stops[k] for k in keys])


def run_plan_review(sq: Squad, board: BoardClient, plan_rel: str) -> list[Stop]:
    docker_images.ensure_image(sq)
    try:
        stop = review_plan(sq, board, plan_rel)
    except InfraError as exc:
        stop = Stop(plan_rel, "infra", str(exc))
    return _finish(sq, board, [stop] if stop else [])


def merge_queued(sq: Squad, board: BoardClient) -> list[Stop]:
    """The `merge` recovery: image ready, then `_finish` drains the queue with `all_merged` (reporting every
    key it merges) and stops the containers if idle."""
    docker_images.ensure_image(sq)
    return _finish(sq, board, [], all_merged=True)


def _finish(sq: Squad, board: BoardClient, result: list[Stop], all_merged: bool = False) -> list[Stop]:
    """A run drains the merge queue before it ends: an item main queued from `waiting` while the run was
    live merges here, its stop joining the result. Then, when nothing runs any more: clean up a task closed
    by hand at `done` or `cancelled` (its group still in Docker), sync every host repo, then stop every
    container (a waiting task's group and volumes stay, so it resumes in them; a merged one already removed
    its own)."""
    # drain_queue decides which stops are this run's to report: hand-queued keys (decided per key when it
    # pops one, so a key queued while the drain runs is included) and dead-drainer rows it requeues; the
    # `merge` recovery passes all_merged so it reports every key it merges.
    result.extend(drain_queue(sq, board, all_merged=all_merged))
    for stop in list(result):   # a per-merge `sync` stop riding on a merged stop, unpacked beside it
        if stop.sync:
            result.insert(result.index(stop) + 1, stop.sync)
            stop.sync = None
    items = board.call("list")
    tasks = [i for i in items if i["kind"] in TASK_KINDS]
    waiting = [i for i in tasks if _waits_for_main(sq, i)]
    if not any(i["stage"] in ACTIVE and i not in waiting for i in tasks):
        held = DockerContainers(sq).owners()
        for item in tasks:
            if (item["stage"] == "done" or item["status"] == "cancelled") and item["key"] in held:
                _cleanup(sq, board, item["key"], note="at finish")
        synced = {s.key for s in result if s.kind == "sync"}   # a repo the per-merge sync already reported
        plan_p = wiring.plan_ports(sq, board)
        for repo in plan_p.repos.repos():
            if repo in synced:
                continue
            try:
                plan_sync(plan_p, sq, repo)
            except SquadError as exc:
                result.append(Stop(repo, "sync", str(exc)))
        # A plan-level item's group still running is a review-plan in progress (it removes its group when done).
        DockerContainers(sq).stop_all(keep={i["key"] for i in items if i["kind"] not in TASK_KINDS} | {"release"})
    return result


def _waits_for_main(sq: Squad, item: dict) -> bool:
    """Blocked, or parked at stage `waiting`: not running, but its sessions must survive. An item at stage
    `review` is running (a re-review in progress), whatever `last_stop` still says from the round before."""
    return item["status"] == "blocked" or item["stage"] == "waiting"
