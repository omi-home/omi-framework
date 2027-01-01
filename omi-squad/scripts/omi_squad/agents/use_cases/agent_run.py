"""One agent run of a task: claim a slot, pick a profile, run the harness in its container, keep the stdout."""
import json
import re
import time

from ...shared.domain.naming import display_name
from ...shared.domain.squad import Squad
from ...shared.domain.squad_core import LINT_RESULT, lint_job
from ...shared.domain.errors import DockerTimeout, InfraError, SquadError
from ..domain.off_hours import run_anyway
from ..domain.report import Outcome, parse_report
from ..domain.usage_limit import reset_stamp
from ..ports import Ports
from . import build_packet
from . import slots as slots_use
from .collect import finish_row, forward_usage_of_finished, record_usage_limit


def _dispatch_resumable(*args):
    from .dispatch import resumable   # dispatch imports this module; lazy breaks the cycle
    return resumable(*args)

STDERR_KEPT = 2000   # last chars of the harness stderr kept when its stdout has no JSON result
START_RETRY_SECONDS = (5, 15, 30)   # a start that dies on the shared database lock retries the same pick (OMI-531)
# the message file's prefix and the reason it names, for `_session_to_continue`
SILENT_STOP = ("silent", "because the model's stream went silent")
MODEL_DOWN_STOP = ("model-down", "because its model was unavailable")
AGENT_RUN_SECONDS = 60 * 60   # the limit of a role RUN_SECONDS does not name
# shortcut: a fixed table of limits by role, move it to a board setting when a workspace needs its own
RUN_SECONDS = {"quality-control-engineer": 120 * 60}
RUNNING_FILE = "running.json"   # the meta of the run whose harness is going; only a killed host command leaves it


def numbered_file(p: Ports, key: str, prefix: str, suffix: str) -> str:
    """The next free `<prefix>-<n><suffix>` name in the task's run folder."""
    numbers = [int(m.group(1)) for name in p.files.names(key, f"{prefix}-*{suffix}")
               if (m := re.fullmatch(rf"{prefix}-(\d+){re.escape(suffix)}", name))]
    return f"{prefix}-{max(numbers, default=0) + 1}{suffix}"



def _usage_limited(board, account: str, parsed: dict, now) -> bool:
    """For a failed run: forward its rate_limit_event lines; True when it hit a usage limit (the board's answer,
    or the usage-limit text, which rests the account here)."""
    answer = board.usage(account, "\n".join(parsed["rate_limit_events"])) if parsed["rate_limit_events"] else None
    if answer and answer["limited"]:
        return True   # the board already rested the account until the limited window resets
    text = parsed["usage_limit_text"]
    if text is None:
        return False
    board.call("squad-config", "account", "rest", account, "--until", reset_stamp(text["resets"], now),
               "--error", f"usage limit: resets {text['resets'] or 'unknown'}")
    return True


def _session_to_continue(p: Ports, key: str, parsed: dict, run: dict, prefix: str, reason: str) -> dict:
    """The stopped run's session, with a new `<prefix>-<n>.md` message that tells the next run to go on with it."""
    message = numbered_file(p, key, prefix, ".md")
    p.files.write(key, message, f"Your previous run stopped {reason}. Continue the task where you left off.\n")
    return {"id": parsed["session_id"], "message": f"/runs/{key}/{message}", "model": run["model"],
            "harness": run["harness"]}


def agent_run(p: Ports, sq: Squad, key: str, *, kind: str, role: str, fresh, finish: bool,
              level: str | None = None, profile: str | None = None, prefer: str | None = None,
              model: str | None = None, effort: str | None = None, session: dict | None = None,
              extra: tuple[str, ...] = ()) -> Outcome | None:
    """Claim a slot, pick a profile and its account, run in the pick's container of the task (created or started,
    stopped after), prepare it, run the harness with the account's secret in its env, push and lint (engineer),
    keep the stdout; always frees the slot.

    Picking: `profile` forces one (`run --profile`); else `prefer` (the task's profile in a fix round) while it can
    run; else the first profile of role + `level` (default the item's effective level) that can run. None → Outcome
    ("quota"). `fresh(h, model, effort)` is the argv of a run from the start on the pick's harness adapter
    `h`; `session` ({"id", "message", "model", "harness"}) is resumed instead when the picked profile can go on with
    it, and run fresh once when the harness no longer has it (`h.session_gone`). A usage limit rests the account and moves the step to the next pick in the same
    step (at most once per account), in the new pick's container (the engineer's share the task's work volume),
    resuming the limited session when the new profile can, else rerunning from the pushed branch; with `finish` the
    work is pushed first, so that branch holds the uncommitted leftovers. An engineer slot is prepared with `--keep-work`: work an earlier run
    never pushed (an infra/quota stop, a collection that never finished) reaches the hub before the branch resets.
    A model that is down or a gateway credential
    error (`h.provider_unavailable`) on a picked, not forced, profile moves the step to the next profile of the level
    the same way, without resting the account; with `finish` the work is pushed first, so a model-down move keeps
    uncommitted work on the pushed branch; a later pick with the same account and model is passed by without a
    run; none left → Outcome("infra"), or Outcome("quota") while one of them
    rests or is in its off hours, with `run_anyway` appended to the detail. A start that dies on the shared database lock (`h.start_locked`) finishes its row as `error` and
    retries the same pick, sleeping `START_RETRY_SECONDS` between tries, at most three retries per step;
    without one left the run ends as a plain failure. The first run of the step whose stream went silent (`silent`
    of the parsed run) resumes its session on the same pick, pushed first with `finish`; a second one, or one with
    no session, moves on as for a model that is down, or ends as a plain failure on a forced profile.
    `model`/`effort` override the profile's."""
    item = p.board.show(key)
    repo = item["repo"] or ""
    level = level or item["effective_level"]
    workdir = f"/ws/{repo}" if repo else "/ws"
    jobs = p.jobs
    limit = RUN_SECONDS.get(role, AGENT_RUN_SECONDS)

    def pick(first: bool) -> dict:
        if profile:
            return p.board.pick(profile)
        if first and prefer:
            try:
                return p.board.pick(prefer)
            except SquadError:   # off, resting, gone or renamed: the task's level decides
                pass
        return p.board.pick_for(role, level, exclude=skipped)

    slot = slots_use.claim(p, sq, kind, key)
    tried, answer, continued, n, name = [], None, False, 0, None
    skipped: tuple[str, ...] = ()   # profiles passed by in this step: their model is unavailable, or whose stream went silent
    unavailable: set[tuple[str, str]] = set()   # (account, model) of each `provider_unavailable` in this step, or whose stream went silent
    provider_error = None
    silent_runs = 0   # runs of this step whose stream went silent: only the first resumes on its pick
    start_retries = 0   # locked-database retries spent in this step (OMI-531)
    try:
        while True:
            if answer is None:
                try:
                    answer = pick(not tried and not skipped)   # before the run row: no profile ready starts nothing
                except SquadError as exc:
                    if str(exc).startswith("quota:") and skipped and "resting until" not in str(exc) \
                            and "off hours until" not in str(exc):
                        # none rests or waits for its off hours: no wait brings a profile of the level back
                        return Outcome("infra", f"{provider_error}; no other {role} profile of level {level} can run")
                    if str(exc).startswith("quota:"):
                        detail = str(exc).removeprefix("quota:").strip()
                        return Outcome("quota", detail + run_anyway(detail, role, key))
                    raise
                if (answer["account"], model or answer["model"]) in unavailable:
                    skipped += (answer["profile"],)
                    answer = None
                    continue
                if answer["account"] in tried:
                    return Outcome("quota", f"{answer['account']} hit its usage limit again in this step")
                tried.append(answer["account"])
            h = p.harnesses.adapter(answer["harness"])
            run_model, run_effort = model or answer["model"], effort or answer["effort"]
            meta = {"profile": answer["profile"], "level": answer.get("level"), "harness": answer["harness"],
                    "model": run_model, "effort": run_effort, "account": answer["account"]}
            run = {**meta, "run_id": p.board.agent_run_start(
                key, slot=role, **{k: meta[k] for k in ("account", "profile", "harness", "model", "effort")})}
            n += 1
            try:
                picked = p.containers.ensure(key, display_name(answer["profile"], run_model, run_effort, answer["harness"]),
                                       home=kind, work=kind == "eng", harness=answer["harness"], extra=extra)
                if picked != name:
                    if name:
                        p.containers.stop(name)   # the limited profile's container stays in the group, stopped
                        if kind != "eng":
                            continued = False   # no shared work volume: the new container's workspace is prepared
                    name = picked
                resuming = session is not None and _dispatch_resumable(p, answer, run_model, session["model"],
                                                              session.get("harness"))
                argv = (h.resume_cmd(session["id"], session["message"], role, run_model, run_effort, answer)
                        if resuming else fresh(h, run_model, run_effort))
                if kind == "eng" and n == 1:
                    p.board.assign(key, role)
                if not (resuming and continued):   # a limited session goes on in the workspace as it is
                    if n > 1:   # start the rerun from the pushed branch, not the earlier run's leftovers
                        p.containers.exec_(name, ["git", "reset", "-q", "--hard"], workdir=workdir, check=False)
                        p.containers.exec_(name, ["git", "clean", "-q", "-f", "-d"], workdir=workdir, check=False)
                    prepared = p.jobs.prepare_slot(name, repo, key, keep_work=role == "engineer")
                    state = p.state.load(key)
                    if state["base_sha"] is None:
                        state["base_sha"] = prepared["base_sha"]
                        p.state.save(key, state)
                    if role == "engineer":
                        p.files.remove(key, "report.md")   # the report must come from this run
                        build_packet.build(p, sq, key, f"task/{key}")
                rules = p.templates.text(role, "AGENTS.md")
                for path, text in h.files_for(role, answer, rules, run_model, run_effort).items():
                    p.containers.write_file(name, path, text)
                env = h.env_for(answer, p.board.secret(answer["account"]), role)
                def keep_run(stdout, stderr, session_id, timed_out=False):
                    record = {"meta": {**run, "slot": role, "role": role}, "stdout": stdout or ""}
                    if not session_id:   # no JSON result: the harness stderr is the only hint why
                        record["stderr"] = (stderr or "")[-STDERR_KEPT:]
                    if timed_out:   # collect reads a hung engineer's report only from a record it marked
                        record["timed_out"] = True
                    p.files.write(key, numbered_file(p, key, "run", ".json"), json.dumps(record))

                def push():
                    done = p.jobs.job(name, "slot_job", "finish", "--repo", f"/ws/{repo}",
                                      "--branch", f"task/{key}", "--message", f"chore: leftovers of {key}",
                                      "--base", sq.base_branch)
                    p.files.write(key, "finish.json", json.dumps(done))

                def lint():
                    try:
                        result = p.jobs.job(name, *lint_job(key))
                    except InfraError:
                        return   # the gate runs the same job, meets the same fault and stops with it
                    p.files.write(key, LINT_RESULT, json.dumps(result))

                if role == "engineer":
                    p.files.remove(key, LINT_RESULT)   # the result must come from this run
                p.files.write(key, RUNNING_FILE, json.dumps({**run, "slot": role, "role": role}))
                try:
                    try:
                        result = p.containers.exec_(name, argv, workdir=workdir, check=False, env=env,
                                              timeout=limit)
                    finally:
                        p.files.remove(key, RUNNING_FILE)
                except DockerTimeout as timed_out:
                    log = numbered_file(p, key, "stalled", ".log")
                    p.files.write(key, log, (timed_out.stdout or "") + (timed_out.stderr or ""))
                    push_error = None
                    # shortcut: a hung run keeps its commits, pushed exactly as a finished run's; when the agent
                    # wrote its report it finished and only the harness hung, so the run goes on as finished.
                    # Stop the still-running agent first (stop+re-ensure the container) so the push never commits
                    # files it is still writing; the slot's tree lives on the work volume, kept across stop/start.
                    if finish:
                        p.containers.stop(name)
                        try:
                            p.containers.ensure(key, display_name(answer["profile"], run_model, run_effort, answer["harness"]),
                                                home=kind, work=kind == "eng", harness=answer["harness"], extra=extra)
                        except InfraError as exc:
                            push_error = str(exc)
                    if finish and push_error is None:
                        try:
                            push()
                        except InfraError as exc:
                            push_error = str(exc)
                    if push_error is None and role == "engineer" and \
                            parse_report(p.files.read(key, "report.md") or "")["status"] is not None:
                        keep_run(timed_out.stdout, timed_out.stderr, None, timed_out=True)
                        lint()
                        return None
                    detail = (f"{role} run passed {limit // 60} min with no result; "
                              f"see /runs/{key}/{log}")
                    if push_error is not None:
                        detail += f"; push failed: {push_error}"
                    p.board.agent_run(key, run=run["run_id"], outcome="error")
                    return Outcome("stalled", detail)
                parsed = h.parse_result(result.stdout, run_model)
                if resuming and not parsed["session_id"] and h.session_gone(result.stdout, result.stderr):
                    finish_row(p, key, {**run, "slot": role, "role": role}, parsed, "error")
                    session, continued = None, False   # once fresh, on the same pick: its account was not used up
                    continue
                if not parsed["ok"] and start_retries < len(START_RETRY_SECONDS) and \
                        h.start_locked(result.stdout, result.stderr):
                    finish_row(p, key, {**run, "slot": role, "role": role}, parsed, "error")
                    time.sleep(START_RETRY_SECONDS[start_retries])
                    start_retries += 1
                    continue   # the same pick (answer kept), the same session when there was one
                silent = not parsed["ok"] and parsed.get("silent", False)
                if silent:
                    silent_runs += 1
                    if silent_runs == 1 and parsed["session_id"]:
                        keep_run(result.stdout, result.stderr, parsed["session_id"])
                        finish_row(p, key, {**run, "slot": role, "role": role}, parsed, "error")
                        if finish:
                            push()   # as for a model that is down
                        session = _session_to_continue(p, key, parsed, run, *SILENT_STOP)
                        continued = True
                        continue   # the same pick (answer kept)
                if not parsed["ok"] and not profile and \
                        (silent or h.provider_unavailable(result.stdout, result.stderr)):
                    keep_run(result.stdout, result.stderr, parsed["session_id"])
                    finish_row(p, key, {**run, "slot": role, "role": role}, parsed, "error")
                    if finish:
                        push()   # the next run may reset the workspace, or there may be no next run
                    skipped += (answer["profile"],)
                    unavailable.add((answer["account"], run_model))
                    provider_error = parsed["error"]
                    if h.RESUME_ACROSS_ACCOUNTS and parsed["session_id"]:
                        stop = SILENT_STOP if silent else MODEL_DOWN_STOP
                        session = _session_to_continue(p, key, parsed, run, *stop)
                        continued = True
                    tried.remove(answer["account"])   # never rested: the account's other models still work
                    answer = None
                    continue
                if not parsed["ok"] and _usage_limited(p.board, answer["account"], parsed, p.clock.now()):
                    record_usage_limit(p, key, {**run, "slot": role, "role": role}, parsed,
                                        numbered_file(p, key, "limited", ".json"), result.stdout)
                    if finish:
                        push()   # as for a model that is down
                    if h.RESUME_ACROSS_ACCOUNTS and parsed["session_id"]:
                        session = _session_to_continue(p, key, parsed, run, "usage-limit", "at a usage limit")
                        continued = True
                    answer = None   # the limited account now rests: the next pick passes it by
                    continue
                keep_run(result.stdout, result.stderr, parsed["session_id"])
                if finish:
                    push()
                    if role == "engineer":
                        lint()
            except BaseException:
                p.board.agent_run(key, run=run["run_id"], outcome="error")   # never leave the row "running"
                raise
            if parsed["ok"]:   # after the run file and the push: nothing here can lose the finished run
                forward_usage_of_finished(p, key, answer["account"], parsed)
            return None
    finally:
        if name:
            p.containers.stop(name)
        slots_use.release(p, sq, slot)


