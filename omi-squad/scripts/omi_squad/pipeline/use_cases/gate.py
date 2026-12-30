"""The gate: rebase the task branch on the base branch and force-push it, then omi-lint on the
change and the tree, and each app's verify, in the task's gate container."""
from ..domain.findings import _slug
from ..domain.lint_result import blocking, gate_text, line, linter_output, ruled_comments
from ..domain.rebase_conflict import conflict_text
from ..domain.stops import Stop, uncollected_stop
from ..domain.verify_commands import _verify_commands, browser_command, related_command, touches_web
from ..ports import Ports
from ...shared.domain import naming
from ...shared.domain.squad import Squad, coverage_of, related_of
from ...shared.domain.squad_core import lint_job


def gate(p: Ports, sq: Squad, key: str) -> tuple[bool, str, list[str], Stop | None]:
    """Rebase the task branch on the base branch and force-push it, then omi-lint (the change
    against the task, and the tree) and each app's verify, in the task's gate container. Returns (ok, text for
    the engineer when not ok, paths outside Files — empty when there are none, a stop an `uncollected` refusal
    already shaped for main — None otherwise)."""
    p.board.move_stage(key, "gate")
    item = p.board.show(key)
    repo = item["repo"] or ""
    slot = p.agents.claim("gate", key)
    results = []
    linters = []   # ends the summary, and the engineer's text of a refusal
    try:
        files = [f["path"] for f in item["files"]]
        # A task touching web files gates in the browser image, so its page smoke test can load (OMI-361).
        extra = ("browser",) if touches_web(files) else ()
        stop_gate(p, sq, key)   # a killed command's gate job may still run in there
        name = p.containers.ensure(key, "gate", home=None, work=False, extra=extra)
        p.jobs.prepare_slot(name, repo, key)
        # Before the rebase, so the files a finding excuses are remembered even when this gate then stops on a
        # conflict, no changes or outside Files.
        p.agents.write_lint_task(key)
        # Rebase first, so omi-lint and verify judge the rebased tree (develop may have moved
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
        change = p.jobs.job(name, "gate_job", "change", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                            "--base", sq.base_branch)
        if change["empty"]:
            results.append("change: FAIL no changes on the branch")
            return False, ("The gate refused the change: no changes on the branch.\n\nCommit the work; when the "
                           "task needs no change, report `Status: BLOCKED` and say why."), [], None
        lint = p.jobs.job(name, *lint_job(key))
        violations = blocking(lint)
        linters = linter_output(lint)
        results.append(f"lint: FAIL {len(violations)}" if violations else "lint: ok")
        results.extend(line(v) for v in violations)
        ruled = ruled_comments(lint)
        results.extend(f"{text} (explained by a Ruling line)" for text in ruled)
        results.extend(f"{group}: off" for group in lint.get("off", []))
        outside = [v["path"] for v in violations if v["rule"] == "scope"] + lint["auto_scope"]
        if outside:
            if lint["auto_scope"]:
                results.append("tests or docs outside Files: " + ", ".join(lint["auto_scope"]))
            text = ("The gate refused the change: these files are outside the task's Files list:\n"
                    + "\n".join(f"- {path}" for path in outside)
                    + "\n\nUndo those changes (or move them out of this task) and commit.")
            return False, "\n".join([text, *linters]), outside, None
        fixable = [v for v in violations if v["rule"] != "uncollected-test"]
        if fixable:
            return False, "\n".join([gate_text(fixable), *linters]), [], None
        if violations:
            return False, gate_text(violations), [], uncollected_stop(key, [v["path"] for v in violations])
        selected, skipped = _verify_commands(sq, repo, p.repos.repo_of, files)
        results.extend(f"skipped: {cmd}" for cmd in skipped)
        apps = {app["path"]: app for app in sq.apps}
        checks = []
        for i, (app, cmd) in enumerate(selected, start=1):
            related = related_of(apps[app], cmd)
            run = cmd
            if related:
                related_run = related_command(app, repo, related, files, change)
                if related_run is not None:
                    run = related_run
            checks.append((f"gate-{_slug(app)}-{i}.log", f"/ws/{app}", run, cmd, app, coverage_of(apps[app], cmd)))
        if extra:
            # Only browser files under a selected app's repo-relative path (F-138), like `covers` maps.
            prefixes = [app.removeprefix(repo).lstrip("/") for app, _ in selected]
            for browser_file in change["browser_files"]:
                if any(not pre or browser_file == pre or browser_file.startswith(pre + "/")
                       for pre in prefixes):
                    cmd, log = browser_command(browser_file)
                    checks.append((log, f"/ws/{repo}", cmd, cmd, None, None))
        untested = []
        total_seconds = 0
        for log, cwd, cmd, source, app, coverage in checks:
            if not cmd:
                results.append(f"no related tests: {source}")
                continue
            flags = ("--coverage", coverage) if coverage else ()
            done = p.jobs.job(name, "gate_job", "verify", "--cwd", cwd, "--log", f"/runs/{key}/{log}", *flags,
                              "--", cmd)
            total_seconds += done["seconds"]
            if not done["ok"]:
                results.append(f"{cmd}: FAIL exit {done['exit']}\n{done['tail']}")
                if total_seconds > 300:
                    results.append(f"slow gate: {total_seconds} s, above 300 s")
                return False, (f"The gate failed: `{cmd}` exited {done['exit']} (full log /runs/{key}/{log}).\n\n"
                               f"Last lines:\n```\n{done['tail']}\n```\n\nFix it and commit."), [], None
            results.append(f"{cmd}: ok ({done['seconds']} s)\n{done['tail']}")
            if coverage:
                found = p.jobs.job(name, "gate_job", "untested", "--root", "/ws", "--task", f"/runs/{key}/lint.json",
                                   "--app", app, "--coverage", f"{cwd}/{coverage}")
                if found["error"]:
                    results.append(f"untested-lines: not checked for {app}: {found['error']}")
                untested += found["untested"]
                results.extend(line(v) for v in found["untested"])
        if total_seconds > 300:
            results.append(f"slow gate: {total_seconds} s, above 300 s")
        state = p.state.load(key)
        state["gated_sha"] = rebased["head_sha"]
        state["gated_patch_id"] = change["patch_id"]
        # For the review request; an omi-lint from before `clean` gives none.
        state["lint_groups"] = {"clean": lint.get("clean", []), "off": lint.get("off", [])}
        state["untested"] = untested
        state["ruled_comments"] = ruled
        p.state.save(key, state)
        return True, "", [], None
    finally:
        stop_gate(p, sq, key)
        p.agents.release(slot)
        p.runs.append(key, "summary.md", "\n## Gate\n\n" + "\n".join(results + linters) + "\n")


def stop_gate(p: Ports, sq: Squad, key: str) -> None:
    p.containers.stop(naming.container_name(sq, key, "gate"))
