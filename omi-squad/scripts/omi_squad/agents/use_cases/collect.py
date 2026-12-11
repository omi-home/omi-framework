"""Collect a run: record its row, read its report, release skipped findings, write the summary."""
import json
import re
import sys
from pathlib import Path

from ...shared.domain.paths import runs_dir
from ...shared.domain.squad import Squad
from ..domain.report import Outcome, parse_report
from ..ports import Ports


def _forward_usage(board, account: str, parsed: dict) -> dict | None:
    """Send the run's rate_limit_event lines to the board (it records them and rests a limited account)."""
    return board.usage(account, "\n".join(parsed["rate_limit_events"])) if parsed["rate_limit_events"] else None


def _forward_usage_of_finished(p: Ports, key: str, account: str, parsed: dict) -> None:
    """For a finished run: a board error only costs the quota samples, never the run (logged, not raised)."""
    from ...shared.domain.errors import InfraError, SquadError
    try:
        _forward_usage(p.board, account, parsed)
    except (SquadError, InfraError) as exc:
        print(f"omi-squad: {key}: usage events of {account} not recorded: {exc}", file=sys.stderr)


def _finish_row(p: Ports, key: str, meta: dict, parsed: dict, outcome: str) -> None:
    p.board.agent_run(key, run=meta.get("run_id"), slot=meta["slot"], profile=meta["profile"],
                    harness=p.harnesses.adapter(meta.get("harness")).NAME,
                    model=parsed["model"] or meta["model"], effort=meta["effort"], account=meta.get("account"),
                    session=parsed["session_id"],
                    input_tokens=parsed["input_tokens"], output_tokens=parsed["output_tokens"],
                    cache_read_tokens=parsed["cache_read_tokens"],
                    cache_creation_tokens=parsed["cache_creation_tokens"], cost=parsed["cost_usd"],
                    duration_ms=parsed["duration_ms"], outcome=outcome, skills=json.dumps(parsed["skills"]))


def _record_usage_limit(p: Ports, key: str, meta: dict, parsed: dict, path: Path, stdout: str) -> None:
    """A run stopped by a usage limit: its row ends `usage_limit` and its stdout goes to limited-<n>.json, out of
    `collect`'s way (it never counts and never sets the session)."""
    path.write_text(json.dumps({"meta": meta, "stdout": stdout}), encoding="utf-8")
    _finish_row(p, key, meta, parsed, "usage_limit")


def _record(p: Ports, key: str, state: dict, run_file: Path) -> dict:
    data = json.loads(run_file.read_text(encoding="utf-8"))
    meta = data["meta"]
    parsed = p.harnesses.adapter(meta.get("harness")).parse_result(data["stdout"])
    if data.get("stderr"):
        parsed["error"] = f"{parsed['error']}; stderr: {' '.join(data['stderr'].split())}"   # one stop line
    if run_file.name not in state["recorded"]:
        _finish_row(p, key, meta, parsed, "ok" if parsed["ok"] else "error")
        if parsed["session_id"]:
            state[f"{meta['role']}_session"] = parsed["session_id"]
            state[f"{meta['role']}_session_harness"] = p.harnesses.adapter(meta.get("harness")).NAME
        state["recorded"].append(run_file.name)
    return {**parsed, "role": meta["role"]}


def _summary(sq: Squad, key: str, report: dict) -> None:
    runs = runs_dir(sq, key)
    finish = json.loads((runs / "finish.json").read_text(encoding="utf-8")) if (runs / "finish.json").exists() else {}
    files = [f"- {f}" for f in finish.get("files", [])] or ["(none)"]
    lines = [f"# {key} summary", "", "## Files changed", "", *files, "",
             "## Rulings", "", *(report["rulings"] or ["none"]), ""]
    (runs / "summary.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def collect(p: Ports, sq: Squad, key: str) -> Outcome:
    """Record unrecorded runs, then read the latest one and the report. Safe to run again."""
    runs = runs_dir(sq, key)
    state = p.state.load(key)
    files = sorted(runs.glob("run-*.json"), key=lambda p: int(re.search(r"\d+", p.name).group()))
    if not files:
        return Outcome("infra", f"{key}: no agent run to collect")
    latest = [_record(p, key, state, f) for f in files][-1]
    p.state.save(key, state)
    if not latest["ok"]:
        return Outcome("infra", latest["error"])
    if latest["role"] != "engineer":
        return Outcome("ok", "")
    try:
        report_text = (runs / "report.md").read_text(encoding="utf-8")
    except OSError:
        report_text = ""
    report = parse_report(report_text)
    if report["status"] is None:
        # No valid report: the caller (the pipeline) asks the engineer once to write it; other callers treat
        # this like blocked. The item is not moved to blocked here.
        return Outcome("no_report", "engineer wrote no valid report.md")
    if report["status"] != "DONE":
        p.board.move_status(key, "blocked")
        return Outcome(report["status"].lower(), report["question"])
    planned = {f["key"] for f in p.board.finding("list", "--item", key, "--status", "planned") if f["fixed_by"] == key}
    skipped = [k for k in report["skips"] if k in planned]
    if skipped:
        p.board.finding("release", *skipped)
    _summary(sq, key, report)
    return Outcome("ok", "")
