"""Dispatch (the task's first run) and resume (a role's session with a message file)."""
import json

from ...shared.domain.errors import SquadError
from ...shared.domain.squad import Squad
from ..domain.report import Outcome
from ..ports import Ports
from . import build_packet
from .agent_run import agent_run
from .collect import collect, run_names


def last_run(p: Ports, key: str, role: str) -> dict | None:
    """The meta of the role's latest kept run file (profile, model, ...); None when there is none."""
    metas = [json.loads(p.files.read(key, name))["meta"] for name in run_names(p, key)]
    return next((m for m in reversed(metas) if m.get("role") == role), None)


def resumable(p: Ports, answer: dict, model: str, old_model: str | None, old_harness: str | None) -> bool:
    """A session goes on under a newly picked profile only on the same harness (None: a session older than the
    adapter split, Claude Code's) and model, through an account the harness can resume with; otherwise the step
    runs fresh."""
    return ((old_model is None or old_model == model) and p.harnesses.adapter(old_harness).NAME == answer["harness"]
            and p.harnesses.adapter(answer["harness"]).can_resume(answer))


def dispatch(p: Ports, sq: Squad, key: str, profile: str | None, model: str | None,
             effort: str | None) -> Outcome:
    """The task's first run: on `profile` when given (`run --profile`), else on a profile of the task's level."""
    item = p.board.show(key)
    build_packet.check_design(p, sq, item)
    plan = next((link["target"] for link in item.get("links", []) if link.get("kind") == "plan"), None)
    number = item.get("plan_task_number")
    if plan and number:
        found = [f for f in p.board.files_check(plan, item.get("repo") or "", task=number)
                 if f.get("kind") in ("importer", "path")]
        if found:
            paths = ", ".join(f.get("path") or f.get("module") or "" for f in found)
            raise SquadError(
                f"files-check against develop found {len(found)} issue(s) naming {paths}: "
                + "; ".join(f.get("line") or str(f) for f in found))
    p.board.lock(key)   # all files or none: a conflict raises before anything changes
    p.board.move_stage(key, "running")
    return agent_run(p, sq, key, kind="eng", role="engineer", profile=profile, model=model, effort=effort,
                     fresh=lambda h, m, e: h.build_cmd(f"/runs/{key}/task.md", "engineer", m, e),
                     finish=True) or collect(p, key)


def resume(p: Ports, sq: Squad, key: str, message_file: str, role: str = "engineer",
           profile: str | None = None, prefer: str | None = None) -> Outcome:
    """Resume the role's session with a message file, on `prefer` or the role's last profile while it can run, else
    on a profile of the task's level; `profile` given (`fix --profile`) runs on that profile instead. When the session
    is gone (none stored, the harness cannot find it, or the new profile cannot go on with it)
    run fresh on the task packet plus the message file."""
    state = p.state.load(key)
    session = state[f"{role}_session"]
    last = last_run(p, key, role) or {}

    def fresh(h, model: str, effort: str) -> list[str]:
        task = f"/runs/{key}/task.md"
        argv = h.build_cmd(task, role, model, effort)
        prompt = next(i for i, arg in enumerate(argv) if task in arg)   # the prompt names the packet
        argv[prompt] += f" Then read {message_file} and act on it."
        return argv
    return agent_run(p, sq, key, kind="eng" if role == "engineer" else "rev", role=role, fresh=fresh,
                     profile=profile, prefer=None if profile else (prefer or last.get("profile")),
                     finish=role == "engineer",
                     session={"id": session, "message": message_file, "model": last.get("model"),
                              "harness": state[f"{role}_session_harness"]} if session else None) or collect(p, key)
