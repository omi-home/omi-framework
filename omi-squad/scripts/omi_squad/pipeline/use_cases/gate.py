"""The gate: rebase the task branch on the base branch and force-push it, then scope, no lost tests,
each app's verify and omi-check, in the task's gate container."""
from ..domain.findings import _slug
from ..domain.collected import uncollected
from ..domain.rebase_conflict import conflict_text
from ..domain import dropped_comments
from ..domain.dropped_tests import allows_drop, hidden_refusal, refusal
from ..domain.stops import Stop, uncollected_stop
from ..domain.verify_commands import _verify_commands, browser_command, touches_web
from ..ports import Ports
from ...shared.domain import naming
from ...shared.domain.squad import Squad


def gate(p: Ports, sq: Squad, key: str) -> tuple[bool, str, list[str], Stop | None]:
    """Rebase the task branch on the base branch and force-push it, then scope, no lost tests, each app's
    verify, omi-check, in the task's gate container. Returns (ok, text for the engineer when not ok, paths
    outside Files — empty when scope passed, a stop an `uncollected` refusal already shaped for main — None
    otherwise)."""
    p.board.move_stage(key, "gate")
    item = p.board.show(key)
    repo = item["repo"] or ""
    slot = p.agents.claim("gate", key)
    results = []
    try:
        files = [f["path"] for f in item["files"]]
        # A task touching web files gates in the browser image, so its page smoke test can load (OMI-361).
        extra = ("browser",) if touches_web(files) else ()
        stop_gate(p, sq, key)   # a killed command's gate job may still run in there
        name = p.containers.ensure(key, "gate", home=None, work=False, extra=extra)
        p.jobs.prepare_slot(name, repo, key)
        # Rebase first, so scope, tests and verify judge the rebased tree (develop may have moved
        # while the engineer ran); a conflict goes back to the engineer, never a stop for main.
        rebased = p.jobs.job(name, "gate_job", "rebase", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                             "--base", sq.base_branch)
        if not rebased["ok"]:
            base_sha = p.state.load(key).get("base_sha")
            log = p.containers.exec_(name, ["git", "log", "--oneline", f"{base_sha}..origin/{sq.base_branch}"],
                                     workdir=f"/ws/{repo}", check=False).stdout.strip()
            results.append("rebase: FAIL " + ", ".join(rebased["conflicts"]))
            return False, conflict_text(key, sq.base_branch, rebased["conflicts"], log), [], None
        results.append("rebase: ok")
        scope = p.jobs.job(name, "gate_job", "scope", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                           "--base", sq.base_branch, "--files", *files)
        if scope.get("empty"):
            results.append("scope: FAIL no changes on the branch")
            return False, ("The gate refused the change: no changes on the branch.\n\nCommit the work; when the "
                           "task needs no change, report `Status: BLOCKED` and say why."), [], None
        if not scope["ok"]:
            text = ("The gate refused the change: these files are outside the task's Files list:\n"
                    + "\n".join(f"- {path}" for path in scope["outside"])
                    + "\n\nUndo those changes (or move them out of this task) and commit.")
            results.append("scope: FAIL " + ", ".join(scope["outside"]))
            return False, text, list(scope["outside"]), None
        results.append("scope: ok")
        counts = p.jobs.job(name, "gate_job", "tests", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                            "--base", sq.base_branch)
        planned_excused = tuple(dict.fromkeys(f["file"] for f in
                                              p.board.finding("list", "--item", key, "--status", "planned")
                                              if f.get("fixed_by") == key))
        state = p.state.load(key)
        saved_excused = tuple(dict.fromkeys(state.get("excused_files") or ()))
        excused = tuple(dict.fromkeys((*saved_excused, *planned_excused)))
        # Remember the excuse now: a later gate must still excuse the loss the finding asked for, even
        # when collect has dismissed it as already fixed or fix_round released it at max_attempts.
        # Saving here (not only on success) keeps it when a later check in this gate fails.
        if excused != saved_excused:
            state["excused_files"] = list(excused)
            p.state.save(key, state)
        suffix = f", excused by findings: {', '.join(excused)}" if excused else ""
        removed, added = counts["removed"], counts["added"]
        asserts_removed, asserts_added = counts.get("asserts_removed", 0), counts.get("asserts_added", 0)
        duplicates = len(counts.get("duplicates") or [])
        detail = f"-{removed} +{added}, asserts -{asserts_removed} +{asserts_added}, duplicates {duplicates}{suffix}"
        text = refusal(counts, frozenset(excused))
        if text is not None and not allows_drop(item.get("body")):
            results.append(f"tests: FAIL {detail}")
            return False, text, [], None
        results.append(f"tests: ok {detail}")
        c_removed, c_added = counts.get("comments_removed", 0), counts.get("comments_added", 0)
        detail = (f"-{c_removed} +{c_added}, shortcuts -{counts.get('shortcuts_removed', 0)} "
                  f"+{counts.get('shortcuts_added', 0)}{suffix}")
        text = dropped_comments.refusal(counts, frozenset(excused))
        if text is not None and not dropped_comments.allows_drop(item.get("body")):
            results.append(f"comments: FAIL {detail}")
            return False, text, [], None
        results.append(f"comments: ok {detail}")
        hidden = counts.get("hidden_tests") or []
        if hidden:
            results.append(f"hidden tests: FAIL {len(hidden)}")
            return False, hidden_refusal(hidden), [], None
        results.append("hidden tests: ok")
        all_commands, _ = _verify_commands(sq, repo, p.repos.repo_of, None)
        # `added_test_files` are repo-relative; map each app path to repo-relative, as `covers` does.
        repo_commands = [(app.removeprefix(repo).lstrip("/"), cmd) for app, cmd in all_commands]
        uncollected_paths = uncollected(counts.get("added_test_files") or [], repo_commands)
        if uncollected_paths:
            text = ("The gate refused the change: these new test files are run by no verify command:\n"
                    + "\n".join(f"- {path}" for path in uncollected_paths)
                    + "\n\nAdd them to a verify command in .omi/omi-setting.json (main does that) and commit.")
            results.append("uncollected: FAIL " + ", ".join(uncollected_paths))
            return False, text, [], uncollected_stop(key, uncollected_paths)
        selected, skipped = _verify_commands(sq, repo, p.repos.repo_of, files)
        results.extend(f"skipped: {cmd}" for cmd in skipped)
        checks = [(f"gate-{_slug(app)}-{i}.log", f"/ws/{app}", cmd) for i, (app, cmd) in enumerate(selected, start=1)]
        if extra:
            # Only browser files under a selected app's repo-relative path (F-138), like `covers` maps.
            prefixes = [app.removeprefix(repo).lstrip("/") for app, _ in selected]
            for browser_file in counts.get("browser_files") or []:
                if any(not pre or browser_file == pre or browser_file.startswith(pre + "/")
                       for pre in prefixes):
                    cmd, log = browser_command(browser_file)
                    checks.append((log, f"/ws/{repo}", cmd))
        checks.append(("gate-omi-check.log", "/ws", "python3 /opt/omi/skills/scripts/omi-check.py --root /ws"))
        for log, cwd, cmd in checks:
            done = p.jobs.job(name, "gate_job", "verify", "--cwd", cwd, "--log", f"/runs/{key}/{log}", "--", cmd)
            results.append(f"{cmd}: {'ok' if done['ok'] else 'FAIL exit ' + str(done['exit'])}\n{done['tail']}")
            if not done["ok"]:
                return False, (f"The gate failed: `{cmd}` exited {done['exit']} (full log /runs/{key}/{log}).\n\n"
                               f"Last lines:\n```\n{done['tail']}\n```\n\nFix it and commit."), [], None
        state = p.state.load(key)
        state["gated_sha"] = rebased["head_sha"]
        state["gated_patch_id"] = scope.get("patch_id")
        state["excused_files"] = list(excused)
        p.state.save(key, state)
        return True, "", [], None
    finally:
        stop_gate(p, sq, key)
        p.agents.release(slot)
        p.runs.append(key, "summary.md", "\n## Gate\n\n" + "\n".join(results) + "\n")


def stop_gate(p: Ports, sq: Squad, key: str) -> None:
    p.containers.stop(naming.container_name(sq, key, "gate"))
