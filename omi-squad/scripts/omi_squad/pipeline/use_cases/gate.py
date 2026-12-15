"""The gate: scope, each app's verify and omi-check, in the task's gate container."""
from ..domain.findings import _slug
from ..domain.verify_commands import _verify_commands
from ..ports import Ports
from ...shared.domain import naming
from ...shared.domain.paths import runs_dir
from ...shared.domain.squad import Squad


def gate(p: Ports, sq: Squad, key: str) -> tuple[bool, str, list[str]]:
    """Scope, each app's verify, omi-check, in the task's gate container. Returns (ok, text for the engineer when
    not ok, paths outside Files — empty when scope passed)."""
    p.board.move_stage(key, "gate")
    item = p.board.show(key)
    repo = item["repo"] or ""
    folder = runs_dir(sq, key)
    slot = p.agents.claim("gate", key)
    results = []
    try:
        name = p.containers.ensure(key, "gate", home=None, work=False)
        prepared = p.jobs.prepare_slot(name, repo, key)
        scope = p.jobs.job(name, "gate_job", "scope", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                           "--base", sq.base_branch, "--files", *[f["path"] for f in item["files"]])
        if not scope["ok"]:
            text = ("The gate refused the change: these files are outside the task's Files list:\n"
                    + "\n".join(f"- {path}" for path in scope["outside"])
                    + "\n\nUndo those changes (or move them out of this task) and commit.")
            results.append("scope: FAIL " + ", ".join(scope["outside"]))
            return False, text, list(scope["outside"])
        results.append("scope: ok")
        selected, skipped = _verify_commands(sq, repo, p.repos.repo_of, [f["path"] for f in item["files"]])
        results.extend(f"skipped: {cmd}" for cmd in skipped)
        checks = [(f"gate-{_slug(app)}-{i}.log", f"/ws/{app}", cmd) for i, (app, cmd) in enumerate(selected, start=1)]
        checks.append(("gate-omi-check.log", "/ws", "python3 /opt/omi/skills/scripts/omi-check.py --root /ws"))
        for log, cwd, cmd in checks:
            done = p.jobs.job(name, "gate_job", "verify", "--cwd", cwd, "--log", f"/runs/{key}/{log}", "--", cmd)
            results.append(f"{cmd}: {'ok' if done['ok'] else 'FAIL exit ' + str(done['exit'])}\n{done['tail']}")
            if not done["ok"]:
                return False, (f"The gate failed: `{cmd}` exited {done['exit']} (full log /runs/{key}/{log}).\n\n"
                               f"Last lines:\n```\n{done['tail']}\n```\n\nFix it and commit."), []
        state = p.state.load(key)
        state["gated_sha"] = prepared["head_sha"]
        p.state.save(key, state)
        return True, "", []
    finally:
        _stop_gate(p, sq, key)
        p.agents.release(slot)
        with (folder / "summary.md").open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n## Gate\n\n" + "\n".join(results) + "\n")


def _stop_gate(p: Ports, sq: Squad, key: str) -> None:
    p.containers.stop(naming.container_name(sq, key, "gate"))
