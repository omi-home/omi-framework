"""One task's pipeline: dispatch -> gate -> review (medium or high risk) -> merge queue, with fix rounds, until a
stop point.

A pipeline ends only at a stop of spec 6.9. Gate failures and rebase conflicts go back to the engineer without
waking main, until max_attempts.
"""
import re

from . import fix_round as fix_round_use
from . import merge
from .gate import gate
from .review import _write, review
from ..domain.findings import _numbered
from ..domain.stops import WAIT_FOR_MAIN, Stop
from ..ports import Ports
from ...agents.domain.report import Outcome, parse_report
from ...shared.domain.paths import runs_dir
from ...shared.domain.squad import Squad


def _outcome_stop(key: str, outcome: Outcome) -> Stop | None:
    return None if outcome.kind == "ok" else Stop(key, outcome.kind, outcome.detail)


def _nudge_no_report(p: Ports, sq: Squad, key: str, stop: Stop | None) -> Stop | None:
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
    # and `run_task` appends the "report nudge" line next to the retry line once the round is over.
    state = p.state.load(key)
    state["report_nudges"] = state.get("report_nudges", 0) + 1
    p.state.save(key, state)
    second = fix_round_use.fix_round(p, sq, key, message, count=False)
    if second is None:
        return None
    if second.kind == "no_report":
        p.board.move_status(key, "blocked")
        return Stop(key, "blocked", "engineer wrote no valid report.md")
    return second


def _max_attempts(key: str, attempts: int, limit: int) -> Stop:
    return Stop(key, "max_attempts",
                f"attempts {attempts}/{limit}: retry with 'omi_squad.py fix {key} <file> --retry'")


def _stop(p: Ports, sq: Squad, key: str, stop: Stop) -> Stop:
    """Record the stop; one where main must act parks the item at stage `waiting`, remembering where it was."""
    state = p.state.load(key)
    state["last_stop"] = stop.kind
    state.pop("hand_queued", None)   # parked again: a later hand `queue add` sets it anew
    started = any(runs_dir(sq, key).glob("run-*.json"))
    # an infra stop before any run is freed back to ready by `_safe`: no park, no stale stage_before_wait
    parks = stop.kind in WAIT_FOR_MAIN and (started or stop.kind != "infra")
    stage = p.board.show(key)["stage"] if parks else None
    if stage and stage != "waiting":   # a stop of a still-waiting item (max_attempts in `fix`) keeps the first
        state["stage_before_wait"] = stage
    p.state.save(key, state)
    if stage and stage != "waiting":
        p.board.move_stage(key, "waiting")
    return stop


def _scope_stop(sq: Squad, key: str, outside: list[str]) -> Stop:
    """The change is outside Files: stop for main (not an attempt), naming the paths and the engineer's reason
    from its report's Ruling lines that name one of them whole (`none` when it gave none)."""
    try:
        report_text = (runs_dir(sq, key) / "report.md").read_text(encoding="utf-8")
    except OSError:
        report_text = ""
    report = parse_report(report_text)
    reasons = [r for r in report["rulings"]
               if any(re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w/-])", r) for path in outside)]
    reason = "; ".join(reasons) if reasons else "none"
    return Stop(key, "scope", f"{', '.join(outside)}; engineer's reason: {reason}")


def run_task(p: Ports, sq: Squad, key: str, start: str = "dispatch", profile: str | None = None,
             model: str | None = None, effort: str | None = None, message_file: str | None = None,
             retry: bool = False) -> Stop:
    reset = None
    nudges_before = p.state.load(key).get("report_nudges", 0)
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
    if start == "review":
        stop = None   # the gate already passed (manual `gate`): no dispatch, no second gate
    elif start == "fix":
        # Answering a question is not a failed round; fixing findings is.
        counted = p.state.load(key).get("last_stop") not in ("needs_decision", "blocked")
        stop = _nudge_no_report(p, sq, key, fix_round_use.fix_round(p, sq, key, message_file, count=counted))
    elif start == "dispatch" and p.state.load(key).get("last_stop") == "max_attempts" \
            and p.state.load(key)["attempts"] >= sq.max_attempts:
        attempts = p.state.load(key)["attempts"]
        stop = _max_attempts(key, attempts, sq.max_attempts)
    else:
        stop = _nudge_no_report(p, sq, key, _outcome_stop(key, p.agents.dispatch(key, profile, model, effort)))

    def done(stop: Stop) -> Stop:
        _log_retry(sq, key, reset)
        _log_nudge(p, sq, key, nudges_before)
        return _stop(p, sq, key, stop)

    if stop:
        return done(stop)
    gated = start == "review"
    while True:
        ok, text, outside = (True, "", []) if gated else gate(p, sq, key)
        gated = False
        if not ok:
            if outside:   # outside Files: main decides (extend Files, or undo) — never a counted round
                return done(_scope_stop(sq, key, outside))
            message = _write(sq, key, _numbered(_names(sq, key), "gate-fail"), text)
            stop = _nudge_no_report(p, sq, key, fix_round_use.fix_round(p, sq, key, message))
            if stop:
                return done(stop)
            continue
        stop = review(p, sq, key)
        if stop:
            return done(stop)
        result = merge._merge(p, sq, key)
        if result["kind"] in ("merged", "infra"):
            merged = Stop(key, result["kind"], result["detail"])
            if result["kind"] == "merged" and result.get("sync"):   # a refused per-merge sync for main
                merged.sync = Stop(result["sync"]["key"], result["sync"]["kind"], result["sync"]["detail"])
            return done(merged)
        stop = _nudge_no_report(p, sq, key,
                                fix_round_use.fix_round(p, sq, key, _write(sq, key, _numbered(_names(sq, key), "conflict"),
                                                                           result["detail"])))
        if stop:
            return done(stop)


def _names(sq: Squad, key: str) -> set[str]:
    """The file names in runs/<KEY>/ (none when it does not exist yet)."""
    folder = runs_dir(sq, key)
    return {path.name for path in folder.iterdir()} if folder.exists() else set()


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


def _log_nudge(p: Ports, sq: Squad, key: str, nudges_before: int) -> None:
    """Append `report nudge` to summary.md when this pipeline nudged. Called at every stop return, after the
    last summary.md rewrite of the round (a valid report's collect rewrites the file wholesale)."""
    if p.state.load(key).get("report_nudges", 0) > nudges_before:
        folder = runs_dir(sq, key)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "summary.md").open("a", encoding="utf-8", newline="\n") as f:
            f.write("\nreport nudge\n")
