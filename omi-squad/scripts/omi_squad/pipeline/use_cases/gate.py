"""The gate: scope, no lost tests, each app's verify and omi-check, in the task's gate container."""
from ..domain.findings import _slug
from ..domain.dropped_tests import allows_drop, refusal
from ..domain.verify_commands import _verify_commands
from ..ports import Ports
from ...shared.domain import naming
from ...shared.domain.squad import Squad


def gate(p: Ports, sq: Squad, key: str) -> tuple[bool, str, list[str]]:
    """Scope, no lost tests, each app's verify, omi-check, in the task's gate container. Returns (ok, text for
    the engineer when not ok, paths outside Files — empty when scope passed)."""
    p.board.move_stage(key, "gate")
    item = p.board.show(key)
    repo = item["repo"] or ""
    slot = p.agents.claim("gate", key)
    results = []
    try:
        name = p.containers.ensure(key, "gate", home=None, work=False)
        prepared = p.jobs.prepare_slot(name, repo, key)
        reviewed_sha = p.state.load(key)["reviewed_sha"]
        if reviewed_sha and reviewed_sha == prepared["head_sha"]:
            text = (f"The gate refused the change: the branch has no new commit since the last review "
                    f"({reviewed_sha[:7]}). Commit your fixes, then report.")
            results.append("scope: FAIL unchanged since review")
            return False, text, []
        scope = p.jobs.job(name, "gate_job", "scope", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                           "--base", sq.base_branch, "--files", *[f["path"] for f in item["files"]])
        if not scope["ok"]:
            text = ("The gate refused the change: these files are outside the task's Files list:\n"
                    + "\n".join(f"- {path}" for path in scope["outside"])
                    + "\n\nUndo those changes (or move them out of this task) and commit.")
            results.append("scope: FAIL " + ", ".join(scope["outside"]))
            return False, text, list(scope["outside"])
        results.append("scope: ok")
        counts = p.jobs.job(name, "gate_job", "tests", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                            "--base", sq.base_branch)
        removed, added = counts["removed"], counts["added"]
        asserts_removed, asserts_added = counts.get("asserts_removed", 0), counts.get("asserts_added", 0)
        duplicates = len(counts.get("duplicates") or [])
        detail = f"-{removed} +{added}, asserts -{asserts_removed} +{asserts_added}, duplicates {duplicates}"
        text = refusal(counts)
        if text is not None and not allows_drop(item.get("body")):
            results.append(f"tests: FAIL {detail}")
            return False, text, []
        results.append(f"tests: ok {detail}")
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
        stop_gate(p, sq, key)
        p.agents.release(slot)
        p.runs.append(key, "summary.md", "\n## Gate\n\n" + "\n".join(results) + "\n")


def stop_gate(p: Ports, sq: Squad, key: str) -> None:
    p.containers.stop(naming.container_name(sq, key, "gate"))
