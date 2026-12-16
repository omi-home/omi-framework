"""The task review: a reviewer of the task's risk on the gated diff, resumed on a re-review."""
from ..domain.findings import FINDING, new_findings
from ..domain.stops import Stop
from ..ports import Ports
from ...shared.domain.squad import Squad

# State marker (JSON-safe False): fresh nits were only partly recorded, so do not stamp the patch.
_UNRECORDED = False


def write(p: Ports, key: str, name: str, text: str) -> str:
    """A message file in runs/<KEY>/; returns its container path."""
    p.runs.write(key, name, text)
    return f"/runs/{key}/{name}"


def review(p: Ports, sq: Squad, key: str) -> Stop | None:
    item = p.board.show(key)
    if item["risk"] not in ("medium", "high"):
        return None
    p.board.move_stage(key, "review")
    state = p.state.load(key)
    # An unchanged patch keeps its last passed review verdict (e.g. after a rebase); no patch id never skips.
    if state.get("reviewed_patch_id") is not None and state.get("reviewed_patch_id") == state.get("gated_patch_id"):
        # Move reviewed_sha to the rebased gated head, so a later re-review diffs from it,
        # not from the pre-rebase commit (which pulls in unrelated develop commits).
        state["reviewed_sha"] = state.get("gated_sha")
        p.state.save(key, state)
        p.runs.append(key, "summary.md", "\nreview: skipped, patch unchanged since the last passed review\n")
        return None
    # Nothing committed since the last review (`gate` on an item stopped at findings): review the whole diff again.
    again = bool(state["reviewer_session"] and state["reviewed_sha"] and state["reviewed_sha"] != state["gated_sha"])
    if p.runs.exists(key, "review.md"):
        p.runs.move(key, "review.md", "review-previous.md")
    logs = p.runs.names(key, "gate-*.log")

    def text(since: bool) -> str:
        diff = f"git diff {state['reviewed_sha']}..HEAD" if since else f"git diff origin/{sq.base_branch}...HEAD"
        lines = [f"# Review request: {key} {item['title']}", "",
                 f"Repository: /ws/{item['repo']} (branch task/{key} checked out)",
                 f"Diff to review: `{diff}`" + (" (changes since your last review)" if since else ""),
                 f"Task packet: /runs/{key}/task.md",
                 "Gate logs (tests already ran; do not re-run them): "
                 + (", ".join(f"/runs/{key}/{n}" for n in logs) or "none"), ""]
        if again:
            lines += [f"Your previous findings: /runs/{key}/review-previous.md. Mark each as fixed or still open "
                      "in a `## Previous findings` section last in the file, and repeat each still-open one as a "
                      "finding line outside it: inside that section, only lines restating a previous finding are "
                      "ignored.", ""]
        lines += [f"Write /runs/{key}/review.md in the review skill's quick format, one finding per line:",
                  "`<file>:L<a>[-<b>]: <bug|risk|nit|q>: <text>`, or `No findings.`"]
        return "\n".join(lines) + "\n"
    request = write(p, key, "review-request.md", text(again))
    # A re-review that cannot resume its session runs fresh: that reviewer never saw the earlier diff.
    full = write(p, key, "review-request-full.md", text(False)) if again else None
    stop = run_reviewer(p, sq, key, request, state["reviewer_session"] if again else None,
                         level=item["risk"], full=full)
    state = p.state.load(key)
    if p.runs.exists(key, "review.md"):
        state["reviewed_sha"] = state["gated_sha"]
    else:   # infra or quota stop: the session may be gone and nothing was reviewed, so the next review starts fresh
        state["reviewed_sha"] = state["reviewer_session"] = state["reviewer_session_harness"] = None
    # A passed review stamps the gated patch; any stop unstamps it so the next review runs fresh.
    # run_reviewer leaves reviewed_patch_id None when fresh nits were only partly recorded, so those
    # retry next review instead of being skipped with the stamp; honor that here.
    if stop is None and state.get("reviewed_patch_id") != _UNRECORDED:
        state["reviewed_patch_id"] = state.get("gated_patch_id")
    else:
        state["reviewed_patch_id"] = None
    p.state.save(key, state)
    return stop


def _fileless_nit(text: str, previous: str) -> bool:
    """A new nit line with no file (`L12: nit: x`): counted by `new_findings`, but `finding add --from`
    without `--file` refuses it, so review stops at `findings` instead of recording it."""
    return any(severity == "nit" and not FINDING.match(line).group(1)
               for severity, line in new_findings(text, previous))


def run_reviewer(p: Ports, sq: Squad, key: str, request: str, session: str | None,
                  level: str | None = None, full: str | None = None) -> Stop | None:
    """Run (or resume) a reviewer of `level` (default the item's) on a request file; a Stop when review.md has
    findings or is missing. A session the picked profile cannot go on with, or one that is gone, runs fresh on
    `full` (the whole diff's request) when given. A resumed review tries the last reviewer's profile first."""
    last = (p.agents.last_run(key, "reviewer") or {}) if session else {}
    kept = p.state.load(key)["reviewer_session_harness"]
    outcome = p.agents.agent_run(key, kind="rev", role="reviewer", level=level, finish=False,
                                 prefer=last.get("profile"),
                                 fresh=lambda h, model, effort: h.build_cmd(full or request, "reviewer", model, effort),
                                 session={"id": session, "message": request, "model": last.get("model"),
                                          "harness": kept} if session
                                 else None) or p.agents.collect(key)
    if outcome.kind != "ok":
        return Stop(key, outcome.kind, outcome.detail)
    written = p.runs.read(key, "review.md")
    if written is None:
        return Stop(key, "blocked", "reviewer wrote no review.md")
    previous = p.runs.read(key, "review-previous.md") or ""
    findings = new_findings(written, previous)
    if any(severity != "nit" for severity, _ in findings):
        return Stop(key, "findings", f"runs/{key}/review.md")
    if _fileless_nit(written, previous):
        # `finding add --from` without --file refuses a file-less line, so it stops like a risk.
        return Stop(key, "findings", f"runs/{key}/review.md")
    if findings:
        state = p.state.load(key)
        recorded = [*state.get("nits_recorded", [])]
        fresh = [line for _, line in findings if line not in recorded]
        if fresh:
            p.runs.write(key, "nits.md", "\n".join(fresh) + "\n")
            added = p.board.finding("add", "--item", key, "--from", p.runs.path(key, "nits.md")) or {}
            keys = added.get("keys") or []
            # Only lines the board returned a key for count as recorded; the rest are retried next review.
            done = fresh[:len(keys)]
            if done:
                recorded.extend(done)
                state["nits_recorded"] = recorded
                p.state.save(key, state)
                p.runs.append(key, "summary.md", f"\nreview: {len(done)} nit(s) recorded as findings\n")
            if len(keys) < len(fresh):
                # Not every fresh nit was recorded: leave reviewed_patch_id unset so the next
                # review of this patch runs and retries them (review() must not stamp it).
                state = p.state.load(key)
                state["reviewed_patch_id"] = _UNRECORDED
                p.state.save(key, state)
    return None
