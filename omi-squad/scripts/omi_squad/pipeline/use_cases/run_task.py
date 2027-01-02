"""One task's pipeline: dispatch -> omi-lint's violations back to the engineer -> gate ->
review (medium or high risk) -> merge queue, with fix rounds, until a stop point.

A pipeline ends only at a stop of spec 6.9. Gate failures and rebase conflicts go back to the engineer without
waking main, until max_attempts.
"""
import json
from pathlib import PurePath

from . import fix_round as fix_round_use
from . import merge
from . import return_lint as return_lint_use
from .gate import gate
from .review import write, review
from ..domain.findings import _numbered
from ..domain.lint_result import names_path, unproven
from ..domain.stops import UNCOUNTED, WAIT_FOR_MAIN, Stop, infra_resume, locked_stop, start_after_quota
from ..ports import Ports
from ...agents.domain.report import Outcome, parse_report
from ...shared.domain.errors import InfraError, SquadError
from ...shared.domain.lint_task import auto_covers
from ...shared.domain.paths import runs_dir
from ...shared.domain.squad import Squad
from ...shared.domain.squad_core import LINT_RESULT


RESCUE_STAGES = ("running", "fixing")   # an engineer's run was going: a killed command left its work unpushed


def _outcome_stop(key: str, outcome: Outcome) -> Stop | None:
    return None if outcome.kind == "ok" else Stop(key, outcome.kind, outcome.detail)


def _is_cut_off(stop: Stop | None) -> bool:
    return stop is not None and stop.kind == "cut_off"


def _nudge_no_report(p: Ports, sq: Squad, key: str, stop: Stop | None,
                     counted: bool = False, profile: str | None = None) -> Stop | None:
    """One free resume asking the engineer to write its missing report. A second miss in the same round is
    the blocked stop for main (`engineer wrote no valid report.md`), as before the nudge existed.
    A run cut off by the output limit is likewise resumed once in the same session with a smaller-steps
    prompt; a second cut-off stops as `infra` with that error. `counted` says the round that produced
    `stop` spent an attempt (a caller-side counted fix round): when the free resume then ends the round
    as infra/quota (or raises InfraError), the attempt is given back — an infra/quota failure is never
    an attempt. `profile` is the one main asked for; without it the resume runs on the last one."""
    if _is_cut_off(stop):
        message = write(p, key, "cutoff-resume.md",
                        "Your previous run hit the output limit. Continue the task from where you left "
                        "off, in smaller steps, commit as you go, and keep reasoning short between "
                        "steps.\n")
        try:
            second = fix_round_use.fix_round(p, sq, key, message, count=False, profile=profile)
        except InfraError:
            if counted:
                fix_round_use.refund(p, key)
            raise
        if second is None:
            return None
        if counted and second.kind in ("cut_off", "infra", "quota"):
            fix_round_use.refund(p, key)
        if _is_cut_off(second):
            return Stop(key, "infra", second.detail)
        return _nudge_no_report(p, sq, key, second, profile=profile)
    if stop is None or stop.kind != "no_report":
        return stop
    message = write(p, key, "report-nudge.md",
                     f"Your run ended without /runs/{key}/report.md. Do not change code unless the task is "
                     f"unfinished; write the report in the format task.md gives, then finish.\n")
    # summary.md is rewritten wholesale by the next valid report's collect: count the nudge in state now,
    # and `run_task` appends the "report nudge" line next to the retry line once the round is over.
    state = p.state.load(key)
    state["report_nudges"] = state.get("report_nudges", 0) + 1
    p.state.save(key, state)
    second = fix_round_use.fix_round(p, sq, key, message, count=False, profile=profile)
    if second is None:
        return None
    if second.kind == "no_report":
        p.board.move_status(key, "blocked")
        return Stop(key, "blocked", "engineer wrote no valid report.md")
    return second


def _forget_proof_nudge(p: Ports, key: str) -> None:
    """The proof round never ran or was cut off uncounted: the mark is cleared so the task can be asked
    again — the start that hands the round out re-marks it asked instead."""
    state = p.state.load(key)
    state.pop("proof_nudged", None)
    p.state.save(key, state)


def _unproven_message(key: str, places: list[str]) -> str:
    """The proof nudge when omi-lint named new branches the report did not prove."""
    more = [f"- and {len(places) - 20} more"] if len(places) > 20 else []
    return "\n".join([
        "omi-lint found new branches without a `Proof:` line:",
        *(f"- {text}" for text in places[:20]),
        *more,
        "For each that is a check, limit, permission or error branch: remove or change it, run the test "
        "that covers it, see that test fail, and restore the code. Where no test fails, write one that does "
        f"and commit it. Then write /runs/{key}/report.md again in full with a `Proof:` line for each, and "
        "a line `Proof: none (<path>:<line> <why>)` for each one that needs no proof.",
    ]) + "\n"


def _nudge_proof(p: Ports, sq: Squad, key: str, profile: str | None = None) -> Stop | None:
    """One free resume per task asking a medium or high risk item's engineer for the proof its DONE report lacks.
    Whatever the second report says, the task goes on: the reviewer sees what is missing. `profile` as in
    `_nudge_no_report`."""
    state = p.state.load(key)
    report = parse_report(p.runs.read(key, "report.md") or "")
    if state.get("proof_nudged") or report["status"] != "DONE" \
            or p.board.show(key)["risk"] not in ("medium", "high"):
        return None
    text = p.runs.read(key, LINT_RESULT)
    branches = unproven(json.loads(text)) if text and report["proof"] else []
    if branches:
        body = _unproven_message(key, branches)
    elif not report["proof"]:
        body = (f"Your report has no `Proof:` line. For each new check, limit, permission or error branch of this "
                f"task: remove or change it, run the test that covers it, see that test fail, and restore the "
                f"code. Where no test fails, write one that does and commit it. Then write /runs/{key}/report.md "
                f"again in full, in the format task.md gives, with its `Proof:` lines, or `Proof: none (<reason>)` "
                f"when the task adds no such behaviour.\n")
    else:
        return None
    state["proof_nudged"] = True
    p.state.save(key, state)
    message = write(p, key, "proof-nudge.md", body)
    try:
        stop = fix_round_use.fix_round(p, sq, key, message, count=False, profile=profile)
    except InfraError:
        _forget_proof_nudge(p, key)
        raise
    if stop and stop.kind in UNCOUNTED:
        _forget_proof_nudge(p, key)
    return _nudge_no_report(p, sq, key, stop, profile=profile)


def _collect_killed(p: Ports, key: str) -> Stop | None:
    """The outcome of a rescued run. An `infra` outcome means no valid report exists for the killed run,
    so `no_report` and the engineer resumes uncounted. A new infra failure of that resume stops as
    `infra` as usual."""
    outcome = p.agents.collect(key, finished=True)
    if outcome.kind == "infra":
        outcome = Outcome("no_report", outcome.detail)
    return _outcome_stop(key, outcome)


def _max_attempts(key: str, attempts: int, limit: int) -> Stop:
    return Stop(key, "max_attempts",
                f"attempts {attempts}/{limit}: retry with 'omi_squad.py fix {key} <file> --retry'")


def _stop(p: Ports, sq: Squad, key: str, stop: Stop) -> Stop:
    """Record the stop; one where main must act parks the item at stage `waiting`, remembering where it was.
    A `quota` stop remembers the stage too, for the next `run`, and is not parked.
    A parked `infra` stop names the command that resumes the task once its cause is fixed."""
    state = p.state.load(key)
    state["last_stop"] = stop.kind
    state.pop("hand_queued", None)   # parked again: a later hand `queue add` sets it anew
    started = bool(p.runs.names(key, "run-*.json"))
    # an infra stop before any run is freed back to ready by `_safe`: no park, no stale stage_before_wait
    parks = stop.kind in WAIT_FOR_MAIN and (started or stop.kind != "infra")
    stage = p.board.show(key)["stage"] if parks or stop.kind == "quota" else None
    if stage and stage != "waiting":   # a stop of a still-waiting item (max_attempts in `fix`) keeps the first
        state["stage_before_wait"] = stage
    p.state.save(key, state)
    if parks and stage and stage != "waiting":
        p.board.move_stage(key, "waiting")
    if stop.kind == "infra" and parks:
        stop = Stop(stop.key, stop.kind,
                    f"{stop.detail}; resume with `{infra_resume(key, state.get('stage_before_wait'), state.get('round_file'))}`",
                    sync=stop.sync)
    return stop


def _scope_stop(p: Ports, key: str, outside: list[str]) -> Stop:
    """The change is outside Files: stop for main (not an attempt), naming the paths and the engineer's reason
    from its report's Ruling lines that name one of them whole (`none` when it gave none)."""
    report = parse_report(p.runs.read(key, "report.md") or "")
    reasons = [r for r in report["rulings"] if any(names_path(r, path) for path in outside)]
    reason = "; ".join(reasons) if reasons else "none"
    return Stop(key, "scope", f"{', '.join(outside)}; engineer's reason: {reason}")


def _go_on_after_quota(p: Ports, key: str) -> str | None:
    """The `start` of a `run` after a usage limit, with the item locked and that stop forgotten; None: from the
    start. A `fix` whose round file is gone also starts from the start. A lock conflict raises before anything
    changes, as in a dispatch."""
    state = p.state.load(key)
    report = parse_report(p.runs.read(key, "report.md") or "")
    start = start_after_quota(state, report["status"] == "DONE")
    if start == "fix" and not p.runs.exists(key, state["round_file"]):
        start = None
    if start:
        p.board.lock(key)
        state["last_stop"] = None
        p.state.save(key, state)
    return start


def run_task(p: Ports, sq: Squad, key: str, start: str = "dispatch", profile: str | None = None,
             model: str | None = None, effort: str | None = None, message_file: str | None = None,
             retry: bool = False, gate_result: tuple | None = None) -> Stop:
    if start == "dispatch" and p.board.show(key)["stage"] in RESCUE_STAGES:
        start = "recover"   # a dispatch resets the branch, dropping what the killed command left unpushed
    after_quota = _go_on_after_quota(p, key) if start == "dispatch" else None
    if after_quota:
        start = after_quota
        if start == "fix":
            message_file = f"/runs/{key}/{p.state.load(key)['round_file']}"
    if (start == "fix" and message_file and PurePath(message_file).name == "proof-nudge.md") \
            or (start == "recover" and p.state.load(key).get("last_stop") == "infra"
                and p.state.load(key).get("round_file") == "proof-nudge.md"):
        # The proof request goes out again (a usage limit stopped its round) or the `gate` an infra stop
        # named resumes it: the task keeps its one request, as `_nudge_proof` promises.
        # shortcut: an infra stop before the engineer started also counts as asked, tell them apart when it turns up in practice
        state = p.state.load(key)
        state["proof_nudged"] = True
        p.state.save(key, state)
    # No engineer runs at this start: `run --profile` holds for its next counted round, and the later ones prefer it.
    named = profile if after_quota == "gate" else None
    # A quota stop at `review` passed the gate already: no engineer runs on the way back to it, also not
    # for a proof or a lint return; the stages `gate` and `fixing`, and a gate failure's fix rounds, keep both.
    from_review = after_quota == "gate" and p.state.load(key).get("stage_before_wait") == "review"
    reset = None
    nudges_before = p.state.load(key).get("report_nudges", 0)
    returns_before = p.state.load(key).get("lint_returns", 0)
    if start == "fix" and retry:
        # Main's explicit decision at the attempt limit: the counter restarts, the session, the branch
        # and the file locks stay. Outside the limit `--retry` resets nothing, whatever the last stop was.
        state = p.state.load(key)
        if state["attempts"] >= sq.max_attempts:
            reset = state["attempts"]
            # Recorded in state (survives summary.md rewrites) at reset time, so even a round that errors out
            # (InfraError from resume) leaves its trace; the summary line lands once at the end (see _log_retry).
            state["retries"] = [*state.get("retries", []), reset]
            state["attempts"] = 0
            p.state.save(key, state)
            p.board.move_status(key, "in_progress")
    lock_error = None
    # message_file is the container path; main reruns on the host, where the file sits in the runs dir.
    rerun = f"fix {key} {runs_dir(sq, key) / PurePath(message_file).name}" if start == "fix" and message_file else f"gate {key}"
    if start == "fix" and message_file and profile:
        rerun += f" --profile {profile}"
    if start in ("gate", "fix", "review", "recover"):
        # Lock before anything runs (the engineer in `fix` included): an auto-added path left in Files
        # from an earlier run (there is no files remove) must still refuse while another item holds it.
        try:
            p.board.lock(key)
        except SquadError as exc:
            lock_error = exc
    rescuing = start == "recover" or (start == "fix" and p.board.show(key)["stage"] in RESCUE_STAGES)
    if rescuing:
        # A `waiting` item is already parked, so a failed rescue keeps it there and _stop names its
        # resume command again; an active one stays put, so the next command still rescues it.
        if lock_error is not None:
            return locked_stop(key, str(lock_error), rerun)
        try:
            p.agents.rescue(key)
        except InfraError as exc:
            stop = Stop(key, "infra", str(exc))
            if p.board.show(key)["stage"] == "waiting":
                return _stop(p, sq, key, stop)
            return stop
    if start in ("review", "gate") or lock_error is not None:
        stop = None   # manual `gate` already ran it: no dispatch, no second gate
    elif start == "fix":
        # Answering a question is not a failed round; fixing findings is. A killed counted round already paid.
        # An infra stop's named `fix`, or a `run` after a quota stop, reruns the same round: use its saved
        # count, so an answered (free) round costs no attempt and a counted round is not charged twice. A
        # rescued round is never counted, whatever the parked round was.
        state = p.state.load(key)
        counted = not rescuing and state.get("last_stop") not in ("needs_decision", "blocked", "locked")
        if after_quota or (not rescuing and state.get("last_stop") == "infra" and message_file
                           and PurePath(message_file).name == state.get("round_file")):
            counted = state.get("round_counted", counted)
        stop = _nudge_no_report(p, sq, key, fix_round_use.fix_round(p, sq, key, message_file, count=counted,
                                                          profile=profile),
                                counted=counted)
    elif start == "recover":
        stop = _nudge_no_report(p, sq, key, _collect_killed(p, key), profile=profile)
    elif start == "dispatch" and p.state.load(key).get("last_stop") == "max_attempts" \
            and p.state.load(key)["attempts"] >= sq.max_attempts:
        attempts = p.state.load(key)["attempts"]
        stop = _max_attempts(key, attempts, sq.max_attempts)
    else:
        if start == "dispatch" and profile:
            state = p.state.load(key)
            state["named_profile"] = profile
            p.state.save(key, state)
        stop = _nudge_no_report(p, sq, key, _outcome_stop(key, p.agents.dispatch(key, profile, model, effort)))

    def done(stop: Stop) -> Stop:
        _log_retry(p, key, reset)
        _log_nudge(p, sq, key, nudges_before)
        _log_lint_returns(p, key, returns_before)
        return _stop(p, sq, key, stop)

    if lock_error is not None:
        return done(locked_stop(key, str(lock_error), rerun))
    if stop:
        return done(stop)
    gated = start == "review"
    while True:
        if gated:
            ok, text, outside, stop = True, "", [], None
        elif start == "gate" and gate_result is not None:
            ok, text, outside, stop = gate_result
            gate_result = None   # the manual gate's result feeds only the first loop iteration
        elif from_review:
            ok, text, outside, stop = gate(p, sq, key)   # the gate passed already: no engineer before it
        else:
            asked = profile if start == "recover" else named
            stop = _nudge_proof(p, sq, key, asked) \
                or return_lint_use.return_lint(p, sq, key, _nudge_no_report, profile=asked)
            if stop:
                return done(stop)
            ok, text, outside, stop = gate(p, sq, key)
        gated = False
        from_review = False
        if not ok:
            if stop is not None and stop.kind == "uncollected":
                return done(stop)
            if outside:
                # A test or doc file outside Files of a listed plugin is added to the task and the gate
                # runs again; only the rest stops for main (extend Files, or undo) — never a counted round.
                lint_task = json.loads(p.runs.read(key, "lint.json"))   # the one this gate was judged by
                auto = [path for path in outside if auto_covers(lint_task, path)]
                rest = [path for path in outside if path not in auto]
                if auto:
                    p.board.files_add(key, auto, "outside Files, auto-added: test or doc")
                    try:
                        p.board.lock(key)
                    except SquadError as exc:
                        return done(locked_stop(key, str(exc), f"gate {key}"))
                if rest:
                    return done(_scope_stop(p, key, rest))
                continue
            message = write(p, key, _numbered(_names(p, key), "gate-fail"), text)
            stop = _nudge_no_report(p, sq, key, fix_round_use.fix_round(p, sq, key, message, profile=named),
                                    counted=True)
            named = None
            if stop:
                return done(stop)
            continue
        stop = review(p, sq, key)
        if stop:
            return done(stop)
        result = merge._merge(p, sq, key)
        if result["kind"] in ("merged", "infra"):
            detail = result["detail"]
            outside_keys = p.state.load(key).get("outside_recorded") or []
            if result["kind"] == "merged" and outside_keys:
                detail = f"{detail} ({len(outside_keys)} outside-Files finding(s) recorded: {', '.join(outside_keys)})"
            merged = Stop(key, result["kind"], detail)
            if result["kind"] == "merged" and result.get("sync"):   # a refused per-merge sync for main
                merged.sync = Stop(result["sync"]["key"], result["sync"]["kind"], result["sync"]["detail"])
            return done(merged)
        stop = _nudge_no_report(p, sq, key,
                                fix_round_use.fix_round(p, sq, key, write(p, key, _numbered(_names(p, key), "conflict"),
                                                                           result["detail"]),
                                                        profile=named),
                                counted=True)
        named = None
        if stop:
            return done(stop)


def _names(p: Ports, key: str) -> set[str]:
    """The file names in runs/<KEY>/ (none when it does not exist yet)."""
    return set(p.runs.names(key, "*"))


def _log_retry(p: Ports, key: str, reset: int | None) -> None:
    """Append the retry line to summary.md when this pipeline reset attempts. Called at every stop return
    (via `done`), after the last summary.md rewrite of the round, so the line survives a valid report's
    wholesale rewrite of summary.md; `_safe`'s finally writes it when the round errored out as well."""
    if reset is None:
        return
    p.runs.append(key, "summary.md", f"\nretry: attempts reset by main (was {reset})\n")


def _log_nudge(p: Ports, sq: Squad, key: str, nudges_before: int) -> None:
    """Append `report nudge` to summary.md when this pipeline nudged. Called at every stop return, after the
    last summary.md rewrite of the round (a valid report's collect rewrites the file wholesale)."""
    if p.state.load(key).get("report_nudges", 0) > nudges_before:
        p.runs.append(key, "summary.md", "\nreport nudge\n")


def _log_lint_returns(p: Ports, key: str, returns_before: int) -> None:
    """Append `lint returns: <n>` to summary.md when omi-lint's violations went back to the engineer in this
    pipeline. Called as `_log_nudge` is."""
    returns = p.state.load(key).get("lint_returns", 0) - returns_before
    if returns:
        p.runs.append(key, "summary.md", f"\nlint returns: {returns}\n")
