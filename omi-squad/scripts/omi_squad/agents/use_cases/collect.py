"""Collect a run: record its row, read its report, release skipped findings, write the summary."""
import json
import re

from ..domain.report import Outcome, parse_report
from ..ports import Ports
from .forward_issues import forward_issues


def _forward_usage(board, account: str, parsed: dict) -> dict | None:
    """Send the run's rate_limit_event lines to the board (it records them and rests a limited account)."""
    return board.usage(account, "\n".join(parsed["rate_limit_events"])) if parsed["rate_limit_events"] else None


def forward_usage_of_finished(p: Ports, key: str, account: str, parsed: dict) -> None:
    """For a finished run: a board error only costs the quota samples, never the run (logged, not raised)."""
    from ...shared.domain.errors import InfraError, SquadError
    try:
        _forward_usage(p.board, account, parsed)
    except (SquadError, InfraError) as exc:
        p.warnings.warn(f"{key}: usage events of {account} not recorded: {exc}")


def finish_row(p: Ports, key: str, meta: dict, parsed: dict, outcome: str) -> None:
    p.board.agent_run(key, run=meta.get("run_id"), slot=meta["slot"], profile=meta["profile"],
                    harness=p.harnesses.adapter(meta.get("harness")).NAME,
                    model=parsed["model"] or meta["model"], effort=meta["effort"], account=meta.get("account"),
                    session=parsed["session_id"],
                    input_tokens=parsed["input_tokens"], output_tokens=parsed["output_tokens"],
                    cache_read_tokens=parsed["cache_read_tokens"],
                    cache_creation_tokens=parsed["cache_creation_tokens"], cost=parsed["cost_usd"],
                    duration_ms=parsed["duration_ms"], outcome=outcome, skills=json.dumps(parsed["skills"]))


def record_usage_limit(p: Ports, key: str, meta: dict, parsed: dict, name: str, stdout: str) -> None:
    """A run stopped by a usage limit: its row ends `usage_limit` and its stdout goes to `name` (limited-<n>.json in
    the run folder), out of `collect`'s way (it never counts and never sets the session)."""
    p.files.write(key, name, json.dumps({"meta": meta, "stdout": stdout}))
    finish_row(p, key, meta, parsed, "usage_limit")


def _record(p: Ports, key: str, state: dict, run_file: str) -> dict:
    data = json.loads(p.files.read(key, run_file))
    meta = data["meta"]
    parsed = p.harnesses.adapter(meta.get("harness")).parse_result(data["stdout"], meta.get("model"))
    if data.get("stderr"):
        parsed["error"] = f"{parsed['error']}; stderr: {' '.join(data['stderr'].split())}"   # one stop line
    if run_file not in state["recorded"]:
        finish_row(p, key, meta, parsed, "ok" if parsed["ok"] else "error")
        if parsed["session_id"]:
            state[f"{meta['role']}_session"] = parsed["session_id"]
            state[f"{meta['role']}_session_harness"] = p.harnesses.adapter(meta.get("harness")).NAME
        state["recorded"].append(run_file)
    return {**parsed, "role": meta["role"], "timed_out": bool(data.get("timed_out"))}


def run_names(p: Ports, key: str) -> list[str]:
    """The task's kept run files (run-<n>.json), oldest first."""
    return sorted(p.files.names(key, "run-*.json"), key=lambda name: int(re.search(r"\d+", name).group()))


def _summary(p: Ports, key: str, report: dict) -> None:
    finish_text = p.files.read(key, "finish.json")
    finish = json.loads(finish_text) if finish_text is not None else {}
    files = [f"- {f}" for f in finish.get("files", [])] or ["(none)"]
    lines = [f"# {key} summary", "", "## Files changed", "", *files, "",
             "## Rulings", "", *(report["rulings"] or ["none"]), ""]
    p.files.write(key, "summary.md", "\n".join(lines))


def collect(p: Ports, key: str, finished: bool = False) -> Outcome:
    """Record unrecorded runs, then read the latest one and the report. Safe to run again. Then forward the run's
    framework issues, whatever the outcome (their lines are warnings). `finished` says the caller knows the run
    has finished, so a failed engineer run's valid report.md is collected as if it had timed out."""
    try:
        return _collect(p, key, finished)
    finally:
        _forward_issues(p, key)


def _forward_issues(p: Ports, key: str) -> None:
    """Never raises: a framework issue never changes the run's outcome."""
    try:
        lines = forward_issues(p, key)
    except Exception as exc:   # any failure here costs only the forwarding, never the run
        lines = [f"{key} framework issues not forwarded ({exc}): runs/{key}/framework-issues.md"]
    for line in lines:
        p.warnings.warn(line)


def _record_runs(p: Ports, key: str) -> dict | None:
    state = p.state.load(key)
    files = run_names(p, key)
    latest = None
    for name in files:
        latest = _record(p, key, state, name)
    if files:
        p.state.save(key, state)
    return latest


def record_runs(p: Ports, key: str) -> None:
    """Record every kept run file that has no row yet and save the state; read no report, move no status."""
    _record_runs(p, key)


def _collect(p: Ports, key: str, finished: bool = False) -> Outcome:
    latest = _record_runs(p, key)
    if latest is None:
        return Outcome("infra", f"{key}: no agent run to collect")
    if not latest["ok"]:
        # A finished engineer run, marked timed_out by agent_run or known finished by the caller
        # (harness-neutral: a session proves nothing for opencode), with a valid report.md.
        hung = latest["role"] == "engineer" and (finished or latest["timed_out"])
        report = parse_report(p.files.read(key, "report.md") or "") if hung else None
        if report is None or report["status"] is None:
            # An engineer run cut off by the output limit (the adapter's typed flag, not its error text):
            # the pipeline resumes it once; a second cut-off stops as infra there. Other roles' cut-off
            # runs stay infra: nothing else handles the kind.
            if latest.get("cut_off") and latest["role"] == "engineer":
                return Outcome("cut_off", latest["error"])
            return Outcome("infra", latest["error"])
    elif latest["role"] != "engineer":
        return Outcome("ok", "")
    else:
        report = parse_report(p.files.read(key, "report.md") or "")
    if report["status"] is None:
        # No valid report: the caller (the pipeline) asks the engineer once to write it; other callers treat
        # this like blocked. The item is not moved to blocked here.
        return Outcome("no_report", "engineer wrote no valid report.md")
    if report["status"] != "DONE":
        p.board.move_status(key, "blocked")
        return Outcome(report["status"].lower(), report["question"])
    planned = {f["key"] for f in p.board.finding("list", "--item", key, "--status", "planned") if f["fixed_by"] == key}
    for k in report["already_fixed"]:
        if k in planned:
            p.board.finding("dismiss", k, "--reason", f"already fixed ({key})")
    skipped = [k for k in report["skips"] if k in planned and k not in report["already_fixed"]]
    plain = [k for k in skipped if k not in report["outside"]]
    if plain:
        p.board.finding("release", *plain)
    by_path: dict[str, list[str]] = {}
    for k in skipped:
        if path := report["outside"].get(k):
            by_path.setdefault(path, []).append(k)
    for path, keys in by_path.items():
        p.board.finding("release", *keys, "--outside", path)
    _summary(p, key, report)
    return Outcome("ok", "")
