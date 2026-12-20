"""status: what runs, what it cost, Docker's resources and the work kept on blocked tasks."""
from ...shared.domain.errors import InfraError
from ...shared.domain.kinds import TASK_KINDS
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad
from ..ports import Ports


def _branch_on_hub(p: Ports, sq: Squad, repo: str, key: str) -> bool:
    return bool(p.git.run(hub_path(sq, repo), "rev-parse", "--verify", "-q", f"task/{key}", check=False))


ORPHAN_STAGES = ("running", "fixing", "gate", "review")


def _resume(p: Ports, item: dict) -> str:
    key = item["key"]
    if "quality-control" in (item.get("labels") or []):
        return f"omi_squad.py quality-control {item.get('repo') or ''}"
    fixes = p.runs.names(key, "fix-*.md") if item["stage"] == "fixing" else []
    numbered = [(int(n[4:-3]), n) for n in fixes if n[4:-3].isdigit()]
    if numbered:
        return f"omi_squad.py fix {key} .omi/squad/runs/{key}/{max(numbered)[1]}"
    return f"omi_squad.py gate {key}"


def status(p: Ports, sq: Squad) -> dict:
    tasks = [i for i in p.board.call("list") if i["kind"] in TASK_KINDS and i["stage"] is not None]
    agent = p.board.call("agent-run", "list")
    per_item = {}
    for r in agent["runs"]:
        sums = per_item.setdefault(r["key"], {"cost_usd": 0.0, "input_tokens": 0, "output_tokens": 0,
                                              "skills": {}, "unpriced": 0})
        sums["cost_usd"] = round(sums["cost_usd"] + (r["cost_usd"] or 0), 6)
        sums["input_tokens"] += r["input_tokens"] or 0
        sums["output_tokens"] += r["output_tokens"] or 0
        if r["cost_usd"] is None and r.get("outcome") != "running":
            sums["unpriced"] += 1
        for name, count in (r.get("skills") or {}).items():
            sums["skills"][name] = sums["skills"].get(name, 0) + count
    states = {i["key"]: p.state.load(i["key"]) for i in tasks}
    items = [{"key": i["key"], "status": i["status"], "stage": i["stage"], "assignee": i["assignee"],
              "attempts": states[i["key"]]["attempts"], "last_stop": states[i["key"]].get("last_stop"),
              **per_item.get(i["key"], {"cost_usd": 0.0, "input_tokens": 0, "output_tokens": 0, "skills": {},
                                         "unpriced": 0})}
             for i in tasks]
    try:
        p.containers.ensure_daemon()
        resources = p.containers.resources()
    except InfraError:
        resources = None
    kept = [{"key": i["key"], "reason": f"blocked: branch task/{i['key']} and its session kept"}
            for i in tasks if i["status"] == "blocked" and _branch_on_hub(p, sq, i["repo"] or "", i["key"])]
    orphaned = [{"key": i["key"], "stage": i["stage"], "resume": _resume(p, i)}
                for i in tasks if i["stage"] in ORPHAN_STAGES and not p.locks.held(f"live-{i['key']}")]
    totals = {**agent["totals"], "unpriced": agent["totals"].get("unpriced",
                     sum(1 for r in agent["runs"]
                         if r["cost_usd"] is None and r.get("outcome") != "running"))}
    return {"items": items, "totals": totals, "docker": resources, "kept": kept, "orphaned": orphaned}
