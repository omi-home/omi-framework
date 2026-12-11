"""One agent run of a task: prepare its container, run the harness, push the branch, then collect the result.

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

from .shared.adapters.harness import registry
from . import packet, slots
from .shared.adapters.docker import cli as docker_cli
from .shared.adapters.docker.containers import DockerContainers
from .shared.domain import naming as docker_naming
from .shared.adapters.board_client import BoardClient
from .shared.adapters.settings_file import PLUGIN_DIR
from .shared.domain.errors import InfraError, SquadError
from .shared.domain.squad import Squad
from .hub import hub_path

STATUSES = ("DONE", "BLOCKED", "NEEDS_DECISION")
TEMPLATES = PLUGIN_DIR / "templates"
# <role>_session_harness: the harness that keeps <role>_session (set and cleared with it; None = claudecode)
EMPTY_STATE = {"attempts": 0, "engineer_session": None, "reviewer_session": None,
               "engineer_session_harness": None, "reviewer_session_harness": None, "base_sha": None,
               "gated_sha": None, "reviewed_sha": None}
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")   # datetime.weekday() order
REST_WITHOUT_RESET = timedelta(hours=1)   # a usage-limit text without a reset time
STDERR_KEPT = 2000   # last chars of the harness stderr kept when its stdout has no JSON result
AGENT_RUN_SECONDS = 60 * 60   # shortcut: one limit for every role, move to a board setting when a role needs its own


@dataclass
class Outcome:
    kind: str     # ok | blocked | needs_decision | infra | quota | stalled | no_report (engineer only)
    detail: str


def load_state(root: Path, key: str) -> dict:
    path = packet.runs_dir(root, key) / "state.json"
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return {**EMPTY_STATE, "recorded": [], **saved}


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


def job(sq: Squad, name: str, job_name: str, *args: str) -> dict:
    """Run /opt/omi/jobs/<job_name>.py in container `name`; its JSON, or InfraError with the job's error."""
    result = DockerContainers(sq).exec_(name, ["python3", f"/opt/omi/jobs/{job_name}.py", *args], check=False)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        data = {"error": (result.stderr.strip().splitlines() or ["no output"])[-1]}
    if result.returncode != 0:
        raise InfraError(f"{job_name} {args[0]} in {name}: {data.get('error')}")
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


def prepare_slot(sq: Squad, name: str, repo: str, key: str) -> dict:
    """Workspace files of the container, then the task branch. The harness's own files (the role's rules) are
    written before each run, not here."""
    for host, target in ((sq.root / ".omi" / "omi-setting.json", "/ws/.omi/omi-setting.json"),
                         (sq.root / ".omi" / "state" / "state.json", "/ws/.omi/state/state.json"),
                         (sq.root / ".omi" / "state" / "baseline.json", "/ws/.omi/state/baseline.json")):
        text = _host_file(host)
        if text is not None:
            if host.name == "omi-setting.json":
                text = _setting_for_repo(text, sq.root, repo)
            DockerContainers(sq).write_file(name, target, text)
    return job(sq, name, "slot_job", "prepare", "--repo", f"/ws/{repo}",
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


def _forward_usage(board: BoardClient, account: str, parsed: dict) -> dict | None:
    """Send the run's rate_limit_event lines to the board (it records them and rests a limited account)."""
    return board.usage(account, "\n".join(parsed["rate_limit_events"])) if parsed["rate_limit_events"] else None


def _forward_usage_of_finished(board: BoardClient, key: str, account: str, parsed: dict) -> None:
    """For a finished run: a board error only costs the quota samples, never the run (logged, not raised)."""
    try:
        _forward_usage(board, account, parsed)
    except (SquadError, InfraError) as exc:
        print(f"omi-squad: {key}: usage events of {account} not recorded: {exc}", file=sys.stderr)


def _usage_limited(board: BoardClient, account: str, parsed: dict) -> bool:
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


def _resumable(answer: dict, model: str, old_model: str | None, old_harness: str | None) -> bool:
    """A session goes on under a newly picked profile only on the same harness (None: a session older than the
    adapter split, Claude Code's) and model, through an account the harness can resume with; otherwise the step
    runs fresh."""
    return ((old_model is None or old_model == model) and registry.adapter(old_harness).NAME == answer["harness"]
            and registry.adapter(answer["harness"]).can_resume(answer))


def last_run(sq: Squad, key: str, role: str) -> dict | None:
    """The meta of the role's latest kept run file (profile, model, ...); None when there is none."""
    files = sorted(packet.runs_dir(sq.root, key).glob("run-*.json"),
                   key=lambda p: int(re.search(r"\d+", p.name).group()))
    metas = [json.loads(f.read_text(encoding="utf-8"))["meta"] for f in files]
    return next((m for m in reversed(metas) if m.get("role") == role), None)


def agent_run(sq: Squad, board: BoardClient, key: str, *, kind: str, role: str, fresh, finish: bool,
              level: str | None = None, profile: str | None = None, prefer: str | None = None,
              model: str | None = None, effort: str | None = None, session: dict | None = None,
              extra: tuple[str, ...] = ()) -> Outcome | None:
    """Claim a slot, pick a profile and its account, run in the pick's container of the task (created or started,
    stopped after), prepare it, run the harness with the account's secret in its env, push (engineer), keep the
    stdout; always frees the slot.

    Picking: `profile` forces one (`run --profile`); else `prefer` (the task's profile in a fix round) while it can
    run; else the first profile of role + `level` (default the item's effective level) that can run. None → Outcome
    ("quota"). `fresh(h, model, effort)` is the argv of a run from the start on the pick's harness adapter
    `h`; `session` ({"id", "message", "model", "harness"}) is resumed instead when the picked profile can go on with
    it, and run fresh once when the harness no longer has it (`h.session_gone`). A usage limit rests the account and moves the step to the next pick in the same
    step (at most once per account), in the new pick's container (the engineer's share the task's work volume),
    resuming the limited session when the new profile can, else rerunning from the pushed branch. `model`/`effort`
    override the profile's."""
    item = board.show(key)
    repo = item["repo"] or ""
    level = level or item["effective_level"]
    workdir = f"/ws/{repo}" if repo else "/ws"
    runs = packet.runs_dir(sq.root, key)

    def pick(first: bool) -> dict:
        if profile:
            return board.pick(profile)
        if first and prefer:
            try:
                return board.pick(prefer)
            except SquadError:   # off, resting, gone or renamed: the task's level decides
                pass
        return board.pick_for(role, level)

    slot = slots.claim(sq, board, kind, key)
    tried, answer, continued, n, name = [], None, False, 0, None
    try:
        while True:
            if answer is None:
                try:
                    answer = pick(not tried)   # before the run row: no profile ready starts nothing
                except SquadError as exc:
                    if str(exc).startswith("quota:"):
                        return Outcome("quota", str(exc).removeprefix("quota:").strip())
                    raise
                if answer["account"] in tried:
                    return Outcome("quota", f"{answer['account']} hit its usage limit again in this step")
                tried.append(answer["account"])
            h = registry.adapter(answer["harness"])
            run_model, run_effort = model or answer["model"], effort or answer["effort"]
            meta = {"profile": answer["profile"], "level": answer.get("level"), "harness": answer["harness"],
                    "model": run_model, "effort": run_effort, "account": answer["account"]}
            run = {**meta, "run_id": board.agent_run_start(
                key, slot=role, **{k: meta[k] for k in ("account", "profile", "harness", "model", "effort")})}
            n += 1
            try:
                picked = DockerContainers(sq).ensure(key, docker_naming.display_name(answer["profile"], run_model, run_effort, answer["harness"]),
                                       home=kind, work=kind == "eng", harness=answer["harness"], extra=extra)
                if picked != name:
                    if name:
                        DockerContainers(sq).stop(name)   # the limited profile's container stays in the group, stopped
                        if kind != "eng":
                            continued = False   # no shared work volume: the new container's workspace is prepared
                    name = picked
                resuming = session is not None and _resumable(answer, run_model, session["model"],
                                                              session.get("harness"))
                argv = (h.resume_cmd(session["id"], session["message"], role, run_effort) if resuming
                        else fresh(h, run_model, run_effort))
                if kind == "eng" and n == 1:
                    board.assign(key, role)
                if not (resuming and continued):   # a limited session goes on in the workspace as it is
                    if n > 1:   # start the rerun from the pushed branch, not the earlier run's leftovers
                        DockerContainers(sq).exec_(name, ["git", "reset", "-q", "--hard"], workdir=workdir, check=False)
                        DockerContainers(sq).exec_(name, ["git", "clean", "-q", "-f", "-d"], workdir=workdir, check=False)
                    prepared = prepare_slot(sq, name, repo, key)
                    state = load_state(sq.root, key)
                    if state["base_sha"] is None:
                        state["base_sha"] = prepared["base_sha"]
                        save_state(sq.root, key, state)
                    if role == "engineer":
                        (runs / "report.md").unlink(missing_ok=True)   # the report must come from this run
                        packet.build(sq.root, board, key, f"task/{key}")
                rules = (TEMPLATES / role / "AGENTS.md").read_text(encoding="utf-8")
                for path, text in h.files_for(role, answer, rules, run_model, run_effort).items():
                    DockerContainers(sq).write_file(name, path, text)
                env = h.env_for(answer, board.secret(answer["account"]), role)
                try:
                    result = DockerContainers(sq).exec_(name, argv, workdir=workdir, check=False, env=env,
                                          timeout=AGENT_RUN_SECONDS)
                except docker_cli.DockerTimeout as timed_out:
                    log = _numbered_file(runs, "stalled", ".log")
                    log.write_text((timed_out.stdout or "") + (timed_out.stderr or ""),
                                   encoding="utf-8", newline="\n")
                    stalled = Outcome("stalled", f"{role} run passed {AGENT_RUN_SECONDS // 60} min with no result; "
                                                 f"see /runs/{key}/{log.name}")
                    board.agent_run(key, run=run["run_id"], outcome="error")
                    return stalled
                parsed = h.parse_result(result.stdout)
                if resuming and not parsed["session_id"] and h.session_gone(result.stdout, result.stderr):
                    _finish_row(board, key, {**run, "slot": role, "role": role}, parsed, "error")
                    session, continued = None, False   # once fresh, on the same pick: its account was not used up
                    continue
                if not parsed["ok"] and _usage_limited(board, answer["account"], parsed):
                    _record_usage_limit(board, key, {**run, "slot": role, "role": role}, parsed,
                                        _numbered_file(runs, "limited", ".json"), result.stdout)
                    if h.RESUME_ACROSS_ACCOUNTS and parsed["session_id"]:
                        message = _numbered_file(runs, "usage-limit", ".md")
                        message.write_text("Your previous run stopped at a usage limit. Continue the task where "
                                           "you left off.\n", encoding="utf-8", newline="\n")
                        session = {"id": parsed["session_id"], "message": f"/runs/{key}/{message.name}",
                                   "model": run_model, "harness": answer["harness"]}
                        continued = True
                    answer = None   # the limited account now rests: the next pick passes it by
                    continue
                record = {"meta": {**run, "slot": role, "role": role}, "stdout": result.stdout}
                if not parsed["session_id"]:   # no JSON result: the harness stderr is the only hint why
                    record["stderr"] = (result.stderr or "")[-STDERR_KEPT:]
                _numbered_file(runs, "run", ".json").write_text(json.dumps(record), encoding="utf-8")
                if finish:
                    done = job(sq, name, "slot_job", "finish", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                               "--message", f"chore: leftovers of {key}", "--base", sq.base_branch)
                    (runs / "finish.json").write_text(json.dumps(done), encoding="utf-8")
            except BaseException:
                board.agent_run(key, run=run["run_id"], outcome="error")   # never leave the row "running"
                raise
            if parsed["ok"]:   # after the run file and the push: nothing here can lose the finished run
                _forward_usage_of_finished(board, key, answer["account"], parsed)
            return None
    finally:
        if name:
            DockerContainers(sq).stop(name)
        slots.release(sq, slot)


def dispatch(sq: Squad, board: BoardClient, key: str, profile: str | None, model: str | None,
             effort: str | None) -> Outcome:
    """The task's first run: on `profile` when given (`run --profile`), else on a profile of the task's level."""
    packet.check_design(sq.root, board.show(key), board)
    board.lock(key)   # all files or none: a conflict raises before anything changes
    board.move_stage(key, "running")
    return agent_run(sq, board, key, kind="eng", role="engineer", profile=profile, model=model, effort=effort,
                     fresh=lambda h, m, e: h.build_cmd(f"/runs/{key}/task.md", "engineer", m, e),
                     finish=True) or collect(sq, board, key)


def resume(sq: Squad, board: BoardClient, key: str, message_file: str, role: str = "engineer") -> Outcome:
    """Resume the role's session with a message file, on the role's last profile while it can run, else on a
    profile of the task's level; when the session is gone (none stored, the harness cannot find it, or the new
    profile cannot go on with it) run fresh on the task packet plus the message file."""
    state = load_state(sq.root, key)
    session = state[f"{role}_session"]
    last = last_run(sq, key, role) or {}

    def fresh(h, model: str, effort: str) -> list[str]:
        task = f"/runs/{key}/task.md"
        argv = h.build_cmd(task, role, model, effort)
        prompt = next(i for i, arg in enumerate(argv) if task in arg)   # the prompt names the packet
        argv[prompt] += f" Then read {message_file} and act on it."
        return argv
    return agent_run(sq, board, key, kind="eng" if role == "engineer" else "rev", role=role, fresh=fresh,
                     prefer=last.get("profile"), finish=role == "engineer",
                     session={"id": session, "message": message_file, "model": last.get("model"),
                              "harness": state[f"{role}_session_harness"]} if session else None) or collect(sq, board, key)


def _finish_row(board: BoardClient, key: str, meta: dict, parsed: dict, outcome: str) -> None:
    board.agent_run(key, run=meta.get("run_id"), slot=meta["slot"], profile=meta["profile"],
                    harness=registry.adapter(meta.get("harness")).NAME,
                    model=parsed["model"] or meta["model"], effort=meta["effort"], account=meta.get("account"),
                    session=parsed["session_id"],
                    input_tokens=parsed["input_tokens"], output_tokens=parsed["output_tokens"],
                    cache_read_tokens=parsed["cache_read_tokens"],
                    cache_creation_tokens=parsed["cache_creation_tokens"], cost=parsed["cost_usd"],
                    duration_ms=parsed["duration_ms"], outcome=outcome, skills=json.dumps(parsed["skills"]))


def _record_usage_limit(board: BoardClient, key: str, meta: dict, parsed: dict, path: Path, stdout: str) -> None:
    """A run stopped by a usage limit: its row ends `usage_limit` and its stdout goes to limited-<n>.json, out of
    `collect`'s way (it never counts and never sets the session)."""
    path.write_text(json.dumps({"meta": meta, "stdout": stdout}), encoding="utf-8")
    _finish_row(board, key, meta, parsed, "usage_limit")


def _record(board: BoardClient, key: str, state: dict, run_file: Path) -> dict:
    data = json.loads(run_file.read_text(encoding="utf-8"))
    meta = data["meta"]
    parsed = registry.adapter(meta.get("harness")).parse_result(data["stdout"])
    if data.get("stderr"):
        parsed["error"] = f"{parsed['error']}; stderr: {' '.join(data['stderr'].split())}"   # one stop line
    if run_file.name not in state["recorded"]:
        _finish_row(board, key, meta, parsed, "ok" if parsed["ok"] else "error")
        if parsed["session_id"]:
            state[f"{meta['role']}_session"] = parsed["session_id"]
            state[f"{meta['role']}_session_harness"] = registry.adapter(meta.get("harness")).NAME
        state["recorded"].append(run_file.name)
    return {**parsed, "role": meta["role"]}


def _summary(sq: Squad, key: str, report: dict) -> None:
    runs = packet.runs_dir(sq.root, key)
    finish = json.loads((runs / "finish.json").read_text(encoding="utf-8")) if (runs / "finish.json").exists() else {}
    files = [f"- {f}" for f in finish.get("files", [])] or ["(none)"]
    lines = [f"# {key} summary", "", "## Files changed", "", *files, "",
             "## Rulings", "", *(report["rulings"] or ["none"]), ""]
    (runs / "summary.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def collect(sq: Squad, board: BoardClient, key: str) -> Outcome:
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
        # No valid report: the caller (the pipeline) asks the engineer once to write it; other callers treat
        # this like blocked. The item is not moved to blocked here.
        return Outcome("no_report", "engineer wrote no valid report.md")
    if report["status"] != "DONE":
        board.move_status(key, "blocked")
        return Outcome(report["status"].lower(), report["question"])
    planned = {f["key"] for f in board.finding("list", "--item", key, "--status", "planned") if f["fixed_by"] == key}
    skipped = [k for k in report["skips"] if k in planned]
    if skipped:
        board.finding("release", *skipped)
    _summary(sq, key, report)
    return Outcome("ok", "")
