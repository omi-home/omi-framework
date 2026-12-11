"""Main's workspace: `setup` (role file, skill deny list) and `status` (what runs, what it cost)."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from . import runs
from .shared.adapters.docker import cli as docker_cli
from .shared.adapters.docker.containers import DockerContainers
from .shared.adapters.board_client import BoardClient
from .shared.adapters.settings_file import PLUGIN_DIR, locate_plugin
from .shared.domain.errors import InfraError
from .shared.domain.squad import Squad
from .shared.adapters.run_state import RunState
from .shared.domain.kinds import TASK_KINDS
from .shared.domain.paths import hub_path

MAIN_DENY = ["omi-skills:execute", "omi-skills:lean", "omi-skills:debug", "omi-skills:backend",
             "omi-skills:database", "omi-skills:e2e", "omi-skills:commit", "omi-skills:review", "omi-skills:audit",
             "omi-skills:quality-control"]


def _omi_setup(root: Path):
    """omi-skills' omi_setup module, imported from the located plugin (its scripts folder on sys.path)."""
    scripts = locate_plugin("omi-skills", root, "OMI_SKILLS_DIR") / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location("omi_setup", scripts / "omi_setup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def setup(root: Path) -> list[str]:
    """Idempotent; never overwrites a role file. Squad settings live on omi-board (`squad-config`), so it never adds
    a `squad` section to omi-setting.json. Returns what changed."""
    root = Path(root)
    changed = []
    agents = root / ".claude" / "AGENTS.md"
    if not agents.exists():
        agents.parent.mkdir(parents=True, exist_ok=True)
        agents.write_text((PLUGIN_DIR / "templates" / "main" / "AGENTS.md").read_text(encoding="utf-8"),
                          encoding="utf-8", newline="\n")
        changed.append(".claude/AGENTS.md created")
    settings = root / ".claude" / "settings.json"
    deny = json.loads(settings.read_text(encoding="utf-8")).get("permissions", {}).get("deny", []) \
        if settings.exists() else []
    missing = [s for s in MAIN_DENY if f"Skill({s})" not in deny]
    if missing:
        _omi_setup(root).apply_isolation(root, missing)
        changed += [f"permissions.deny += Skill({s})" for s in missing]
    return changed


def _branch_on_hub(sq: Squad, repo: str, key: str) -> bool:
    hub = hub_path(sq, repo)
    return hub.exists() and subprocess.run(["git", "-C", str(hub), "rev-parse", "--verify", "-q", f"task/{key}"],
                                           capture_output=True).returncode == 0


def status(sq: Squad, board: BoardClient) -> dict:
    tasks = [i for i in board.call("list") if i["kind"] in TASK_KINDS and i["stage"] is not None]
    agent = board.call("agent-run", "list")
    per_item = {}
    for r in agent["runs"]:
        sums = per_item.setdefault(r["key"], {"cost_usd": 0.0, "input_tokens": 0, "output_tokens": 0, "skills": {}})
        sums["cost_usd"] = round(sums["cost_usd"] + (r["cost_usd"] or 0), 6)
        sums["input_tokens"] += r["input_tokens"] or 0
        sums["output_tokens"] += r["output_tokens"] or 0
        for name, count in (r.get("skills") or {}).items():
            sums["skills"][name] = sums["skills"].get(name, 0) + count
    states = {i["key"]: RunState(sq).load(i["key"]) for i in tasks}
    items = [{"key": i["key"], "status": i["status"], "stage": i["stage"], "assignee": i["assignee"],
              "attempts": states[i["key"]]["attempts"], "last_stop": states[i["key"]].get("last_stop"),
              **per_item.get(i["key"], {"cost_usd": 0.0, "input_tokens": 0, "output_tokens": 0, "skills": {}})}
             for i in tasks]
    try:
        docker_cli.ensure_daemon()
        resources = DockerContainers(sq).resources()
    except InfraError:
        resources = None
    kept = [{"key": i["key"], "reason": f"blocked: branch task/{i['key']} and its session kept"}
            for i in tasks if i["status"] == "blocked" and _branch_on_hub(sq, i["repo"] or "", i["key"])]
    return {"items": items, "totals": agent["totals"], "docker": resources, "kept": kept}


def _stage(item: dict) -> str:
    if item["stage"] == "waiting":
        return f"waiting ({item.get('last_stop') or '?'})"
    return item["stage"] or "-"


def status_text(data: dict) -> str:
    width = max([8] + [len(_stage(i)) for i in data["items"]])
    lines = [f"{i['key']:<10} {i['status']:<12} {_stage(i):<{width}} {i['assignee'] or '-':<8} "
             f"try {i['attempts']}  in {i['input_tokens']} out {i['output_tokens']}  ${i['cost_usd']}"
             + ("  skills " + " ".join(f"{name.removeprefix('omi-skills:')}×{count}"
                                       for name, count in i["skills"].items()) if i["skills"] else "")
             for i in data["items"]] or ["(no task has started)"]
    t = data["totals"]
    lines.append(f"total: {t['runs']} runs, in {t['input_tokens']}, out {t['output_tokens']}, "
                 f"cache read {t['cache_read_tokens']}, ${t['cost_usd']}")
    d = data["docker"]
    lines.append("docker: daemon off" if d is None else
                 f"docker: {d['containers']} containers, {d['volumes']} volumes, "
                 f"images {d['image_bytes'] / 1e9:.1f} GB")
    lines += [f"kept {k['key']}: {k['reason']}" for k in data["kept"]]
    return "\n".join(lines)
