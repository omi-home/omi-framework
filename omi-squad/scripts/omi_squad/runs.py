"""One agent run of a task: prepare a slot, run the harness, push the branch, then collect the result.

Squad-private state per item lives in runs/<KEY>/state.json; every board change goes through the CLI.
Each harness stdout is kept as runs/<KEY>/run-<n>.json until the task merges, so `collect` can replay it.
"""
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from harness import claudecode
from . import docker, packet, slots
from .board import Board
from .config import PLUGIN_DIR, InfraError, Squad, SquadError
from .hub import hub_path

STATUSES = ("DONE", "BLOCKED", "NEEDS_DECISION")
TEMPLATES = PLUGIN_DIR / "templates"
EMPTY_STATE = {"attempts": 0, "engineer_session": None, "reviewer_session": None, "base_sha": None,
               "gated_sha": None, "reviewed_sha": None}
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")   # datetime.weekday() order
REST_WITHOUT_RESET = timedelta(hours=1)   # a usage-limit text without a reset time
STDERR_KEPT = 2000   # last chars of the harness stderr kept when its stdout has no JSON result
SESSION_GONE = "No conversation found"   # Claude Code's stderr when --resume names a session it does not have


@dataclass
class Outcome:
    kind: str     # ok | blocked | needs_decision | infra | quota
    detail: str


def load_state(root: Path, key: str) -> dict:
    path = packet.runs_dir(root, key) / "state.json"
    return {**EMPTY_STATE, "recorded": [], **(json.loads(path.read_text(encoding="utf-8")) if path.exists() else {})}


def save_state(root: Path, key: str, state: dict) -> None:
    path = packet.runs_dir(root, key) / "state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("state.json.tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_report(path: Path) -> dict:
    report = {"status": None, "rulings": [], "skips": [], "question": ""}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return report
    m = re.search(r"^Status:\s*(\S+)", text, re.M)
    if not m or m.group(1) not in STATUSES:
        return report
    report["status"] = m.group(1)
    report["rulings"] = [line.strip() for line in re.findall(r"^(?:Rulings:\s*)?(Ruling:.*)$", text, re.M)]
    report["skips"] = re.findall(r"Ruling:\s*skip\s+(F-\d+)", text)
    q = re.search(r"^Question:\s*(.*)", text, re.M | re.S)
    report["question"] = q.group(1).strip() if q else ""
    return report


def job(sq: Squad, slot: str, name: str, *args: str) -> dict:
    """Run /opt/omi/jobs/<name>.py in a slot; its JSON, or InfraError with the job's error."""
    result = docker.exec_(sq, slot, ["python3", f"/opt/omi/jobs/{name}.py", *args], check=False)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        data = {"error": (result.stderr.strip().splitlines() or ["no output"])[-1]}
    if result.returncode != 0:
        raise InfraError(f"{name} {args[0]} in {slot}: {data.get('error')}")
    return data


def _host_file(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.exists() else None


def _setting_for_repo(text: str, root: Path, repo: str) -> str:
    """The host config with `skills.apps` cut to the apps inside `repo`; paths are relative to /ws as on the host."""
    setting = json.loads(text)
    skills = setting.get("skills")
    if not isinstance(skills, dict) or not isinstance(skills.get("apps"), list):
        return text
    kept = []
    for app in skills["apps"]:
        path = Path(str(app.get("path", "")).replace("\\", "/"))
        if path.is_absolute():
            try:
                path = path.relative_to(root)
            except ValueError:
                continue
        rel = os.path.normpath(path.as_posix()).replace("\\", "/")
        if rel == repo or rel.startswith(repo + "/"):
            kept.append({**app, "path": rel})
    return json.dumps({**setting, "skills": {**skills, "apps": kept}}, indent=2) + "\n"


def prepare_slot(sq: Squad, slot: str, repo: str, key: str, role: str | None = "engineer") -> dict:
    """Workspace files of the container (role file unless role is None, as for the gate), then the task branch."""
    if role:
        docker.write_file(sq, slot, "/ws/.claude/AGENTS.md",
                          (TEMPLATES / role / "AGENTS.md").read_text(encoding="utf-8"))
    for host, target in ((sq.root / ".omi" / "omi-setting.json", "/ws/.omi/omi-setting.json"),
                         (sq.root / ".omi" / "state" / "state.json", "/ws/.omi/state/state.json"),
                         (sq.root / ".omi" / "state" / "baseline.json", "/ws/.omi/state/baseline.json")):
        text = _host_file(host)
        if text is not None:
            if host.name == "omi-setting.json":
                text = _setting_for_repo(text, sq.root, repo)
            docker.write_file(sq, slot, target, text)
    return job(sq, slot, "slot_job", "prepare", "--repo", f"/ws/{repo}",
               "--hub", f"/hub/{hub_path(sq.root, repo).name}", "--branch", f"task/{key}", "--base", sq.base_branch)


def reset_stamp(resets: str | None, now: datetime | None = None) -> str:
    """The UTC stamp of a usage-limit text's reset ("3:45pm", "17:30", "5pm (Europe/Berlin)"): the next such time
    in the named zone or else local time; with a weekday ("Mon 12:00am") the next such time on that weekday. A date
    part is ignored (the reset is a lower bound). None or unreadable: one hour from now."""
    now = now or datetime.now().astimezone()
    zone = now.tzinfo
    m = re.search(r"\(([^)]+)\)", resets or "")
    if m:
        try:
            zone = timezone.utc if m.group(1).upper() == "UTC" else ZoneInfo(m.group(1))
        except (ValueError, ZoneInfoNotFoundError):
            pass
    t = (re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap]m)\b", resets or "", re.I)
         or re.search(r"\b(\d{1,2}):(\d{2})()\b", resets or ""))
    if t is None or int(t.group(1)) > 23 or int(t.group(2) or 0) > 59:
        moment = now + REST_WITHOUT_RESET
    else:
        hour = int(t.group(1)) % 12 + (12 if t.group(3).lower() == "pm" else 0) if t.group(3) else int(t.group(1))
        local = now.astimezone(zone)
        moment = local.replace(hour=hour, minute=int(t.group(2) or 0), second=0, microsecond=0)
        day = re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b", resets.split("(")[0], re.I)   # not the zone
        if day:
            moment += timedelta(days=(WEEKDAYS.index(day.group(1).lower()) - local.weekday()) % 7)
        if moment <= local:
            moment += timedelta(days=7 if day else 1)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _forward_usage(board: Board, account: str, parsed: dict) -> dict | None:
    """Send the run's rate_limit_event lines to the board (it records them and rests a limited account)."""
    return board.usage(account, "\n".join(parsed["rate_limit_events"])) if parsed["rate_limit_events"] else None


def _forward_usage_of_finished(board: Board, key: str, account: str, parsed: dict) -> None:
    """For a finished run: a board error only costs the quota samples, never the run (logged, not raised)."""
    try:
        _forward_usage(board, account, parsed)
    except (SquadError, InfraError) as exc:
        print(f"omi-squad: {key}: usage events of {account} not recorded: {exc}", file=sys.stderr)


def _usage_limited(board: Board, account: str, parsed: dict) -> bool:
    """For a failed run: forward its rate_limit_event lines; True when it hit a usage limit (the board's answer,
    or the usage-limit text, which rests the account here)."""
    answer = _forward_usage(board, account, parsed)
    if answer and answer["limited"]:
        return True   # the board already rested the account until the limited window resets
    text = parsed["usage_limit_text"]
    if text is None:
        return False
    board.call("squad-config", "account", "rest", account, "--until", reset_stamp(text["resets"]),
               "--error", f"usage limit: resets {text['resets'] or 'unknown'}")
    return True


def _numbered_file(runs: Path, prefix: str, suffix: str) -> Path:
    numbers = [int(m.group(1)) for p in runs.glob(f"{prefix}-*{suffix}")
               if (m := re.fullmatch(rf"{prefix}-(\d+){re.escape(suffix)}", p.name))]
    return runs / f"{prefix}-{max(numbers, default=0) + 1}{suffix}"


def agent_run(sq: Squad, board: Board, key: str, *, kind: str, role: str, argv: list[str], meta: dict,
              finish: bool, fresh: list[str] | None = None) -> Outcome | None:
    """Claim a slot, pick the profile's account, prepare the slot, run the harness with the account's secret in
    its env, push (engineer), keep the stdout; always frees the slot. A usage limit rests the account and reruns
    the step on the next one in the same slot (at most once per account); none left → Outcome("quota").
    `fresh`: the argv to run once instead when a resume's session is gone (SESSION_GONE in stderr)."""
    item = board.show(key)
    repo = item["repo"] or ""
    workdir = f"/ws/{repo}" if repo else "/ws"
    runs = packet.runs_dir(sq.root, key)
    slot = slots.claim(sq, board, kind, key)
    tried, resumed = [], False
    try:
        while True:
            try:
                account = board.pick(meta["profile"])   # before the run row: no account ready starts nothing
            except SquadError as exc:
                if str(exc).startswith("quota:"):
                    return Outcome("quota", str(exc).removeprefix("quota:").strip())
                raise
            if account["account"] in tried:
                return Outcome("quota", f"{account['account']} hit its usage limit again in this step")
            tried.append(account["account"])
            run = {**meta, "account": account["account"], "run_id": board.agent_run_start(
                key, slot=slot, account=account["account"],
                **{k: meta.get(k) for k in ("profile", "harness", "model", "effort")})}
            try:
                if kind == "eng" and len(tried) == 1:
                    board.assign(key, slot)
                if not resumed:
                    if len(tried) > 1:   # start the rerun from the pushed branch, not the limited run's leftovers
                        docker.exec_(sq, slot, ["git", "reset", "-q", "--hard"], workdir=workdir, check=False)
                        docker.exec_(sq, slot, ["git", "clean", "-q", "-f", "-d"], workdir=workdir, check=False)
                    prepared = prepare_slot(sq, slot, repo, key, role)
                    state = load_state(sq.root, key)
                    if state["base_sha"] is None:
                        state["base_sha"] = prepared["base_sha"]
                        save_state(sq.root, key, state)
                    if role == "engineer":
                        (runs / "report.md").unlink(missing_ok=True)   # the report must come from this run
                        packet.build(sq.root, board, key, f"task/{key}")
                env = claudecode.env_for(account, board.secret(account["account"]))
                result = docker.exec_(sq, slot, argv, workdir=workdir, check=False, env=env)
                parsed = claudecode.parse_result(result.stdout)
                if fresh and not parsed["session_id"] and SESSION_GONE in (result.stderr or ""):
                    _finish_row(board, key, {**run, "slot": slot, "role": role}, parsed, "error")
                    argv, fresh, resumed = fresh, None, False
                    tried.pop()   # the account was not used up: the fresh run may pick it again
                    continue
                if not parsed["ok"] and _usage_limited(board, account["account"], parsed):
                    _record_usage_limit(board, key, {**run, "slot": slot, "role": role}, parsed,
                                        _numbered_file(runs, "limited", ".json"), result.stdout)
                    if claudecode.RESUME_ACROSS_ACCOUNTS and parsed["session_id"]:
                        message = _numbered_file(runs, "usage-limit", ".md")
                        message.write_text("Your previous run stopped at a usage limit. Continue the task where "
                                           "you left off.\n", encoding="utf-8", newline="\n")
                        argv = claudecode.resume_cmd(parsed["session_id"], f"/runs/{key}/{message.name}", role)
                        resumed = True
                    continue
                record = {"meta": {**run, "slot": slot, "role": role}, "stdout": result.stdout}
                if not parsed["session_id"]:   # no JSON result: the harness stderr is the only hint why
                    record["stderr"] = (result.stderr or "")[-STDERR_KEPT:]
                _numbered_file(runs, "run", ".json").write_text(json.dumps(record), encoding="utf-8")
                if finish:
                    done = job(sq, slot, "slot_job", "finish", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                               "--message", f"chore: leftovers of {key}", "--base", sq.base_branch)
                    (runs / "finish.json").write_text(json.dumps(done), encoding="utf-8")
            except BaseException:
                board.agent_run(key, run=run["run_id"], outcome="error")   # never leave the row "running"
                raise
            if parsed["ok"]:   # after the run file and the push: nothing here can lose the finished run
                _forward_usage_of_finished(board, key, account["account"], parsed)
            return None
    finally:
        slots.release(sq, slot)


def _meta(sq: Squad, profile: str, model: str | None, effort: str | None) -> dict:
    p = sq.profiles[profile]
    return {"profile": profile, "harness": p["harness"], "model": model or p["model"], "effort": effort or p["effort"],
            "account": None}   # agent_run fills it with the account it picks


def dispatch(sq: Squad, board: Board, key: str, profile: str, model: str | None, effort: str | None) -> Outcome:
    packet.check_design(sq.root, board.show(key), board)
    board.lock(key)   # all files or none: a conflict raises before anything changes
    board.move_stage(key, "running")
    meta = _meta(sq, profile, model, effort)
    argv = claudecode.build_cmd(f"/runs/{key}/task.md", "engineer", meta["model"], meta["effort"])
    return agent_run(sq, board, key, kind="eng", role="engineer", argv=argv, meta=meta, finish=True) or collect(
        sq, board, key)


def resume(sq: Squad, board: Board, key: str, message_file: str, role: str = "engineer") -> Outcome:
    """Resume the role's session with a message file; when the session is gone (none stored, or the harness
    cannot find it) run once fresh on the task packet plus the message file."""
    session = load_state(sq.root, key)[f"{role}_session"]
    last = [r for r in board.call("agent-run", "list", key)["runs"] if session and r["session"] == session]
    meta = _meta(sq, last[-1]["profile"] if last and last[-1]["profile"] in sq.profiles else role, None, None)
    fresh = claudecode.build_cmd(f"/runs/{key}/task.md", role, meta["model"], meta["effort"])
    fresh[2] += f" Then read {message_file} and act on it."
    argv = claudecode.resume_cmd(session, message_file, role) if session else fresh
    return agent_run(sq, board, key, kind="eng" if role == "engineer" else "rev", role=role, argv=argv, meta=meta,
                     finish=role == "engineer", fresh=fresh if session else None) or collect(sq, board, key)


def _finish_row(board: Board, key: str, meta: dict, parsed: dict, outcome: str) -> None:
    board.agent_run(key, run=meta.get("run_id"), slot=meta["slot"], profile=meta["profile"], harness=meta["harness"],
                    model=parsed["model"] or meta["model"], effort=meta["effort"], account=meta.get("account"),
                    session=parsed["session_id"],
                    input_tokens=parsed["input_tokens"], output_tokens=parsed["output_tokens"],
                    cache_read_tokens=parsed["cache_read_tokens"],
                    cache_creation_tokens=parsed["cache_creation_tokens"], cost=parsed["cost_usd"],
                    duration_ms=parsed["duration_ms"], outcome=outcome)


def _record_usage_limit(board: Board, key: str, meta: dict, parsed: dict, path: Path, stdout: str) -> None:
    """A run stopped by a usage limit: its row ends `usage_limit` and its stdout goes to limited-<n>.json, out of
    `collect`'s way (it never counts and never sets the session)."""
    path.write_text(json.dumps({"meta": meta, "stdout": stdout}), encoding="utf-8")
    _finish_row(board, key, meta, parsed, "usage_limit")


def _record(board: Board, key: str, state: dict, run_file: Path) -> dict:
    data = json.loads(run_file.read_text(encoding="utf-8"))
    meta, parsed = data["meta"], claudecode.parse_result(data["stdout"])
    if data.get("stderr"):
        parsed["error"] = f"{parsed['error']}; stderr: {' '.join(data['stderr'].split())}"   # one stop line
    if run_file.name not in state["recorded"]:
        _finish_row(board, key, meta, parsed, "ok" if parsed["ok"] else "error")
        if parsed["session_id"]:
            state[f"{meta['role']}_session"] = parsed["session_id"]
        state["recorded"].append(run_file.name)
    return {**parsed, "role": meta["role"]}


def _summary(sq: Squad, key: str, report: dict) -> None:
    runs = packet.runs_dir(sq.root, key)
    finish = json.loads((runs / "finish.json").read_text(encoding="utf-8")) if (runs / "finish.json").exists() else {}
    files = [f"- {f}" for f in finish.get("files", [])] or ["(none)"]
    lines = [f"# {key} summary", "", "## Files changed", "", *files, "",
             "## Rulings", "", *(report["rulings"] or ["none"]), ""]
    (runs / "summary.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def collect(sq: Squad, board: Board, key: str) -> Outcome:
    """Record unrecorded runs, then read the latest one and the report. Safe to run again."""
    runs = packet.runs_dir(sq.root, key)
    state = load_state(sq.root, key)
    files = sorted(runs.glob("run-*.json"), key=lambda p: int(re.search(r"\d+", p.name).group()))
    if not files:
        return Outcome("infra", f"{key}: no agent run to collect")
    latest = [_record(board, key, state, f) for f in files][-1]
    save_state(sq.root, key, state)
    if not latest["ok"]:
        return Outcome("infra", latest["error"])
    if latest["role"] != "engineer":
        return Outcome("ok", "")
    report = read_report(runs / "report.md")
    if report["status"] is None:
        board.move_status(key, "blocked")
        return Outcome("blocked", "engineer wrote no valid report.md")
    if report["status"] != "DONE":
        board.move_status(key, "blocked")
        return Outcome(report["status"].lower(), report["question"])
    planned = {f["key"] for f in board.finding("list", "--item", key, "--status", "planned") if f["fixed_by"] == key}
    skipped = [k for k in report["skips"] if k in planned]
    if skipped:
        board.finding("release", *skipped)
    _summary(sq, key, report)
    return Outcome("ok", "")
