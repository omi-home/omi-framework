"""The task review: a reviewer of the task's risk on the gated diff, resumed on a re-review."""
from ..domain.findings import has_findings
from ..domain.stops import Stop
from ..ports import Ports
from ...shared.domain.paths import runs_dir
from ...shared.domain.squad import Squad


def _write(sq: Squad, key: str, name: str, text: str) -> str:
    """A message file in runs/<KEY>/; returns its container path."""
    (runs_dir(sq, key) / name).write_text(text, encoding="utf-8", newline="\n")
    return f"/runs/{key}/{name}"


def review(p: Ports, sq: Squad, key: str) -> Stop | None:
    item = p.board.show(key)
    if item["risk"] not in ("medium", "high"):
        return None
    p.board.move_stage(key, "review")
    state = p.state.load(key)
    folder = runs_dir(sq, key)
    previous = folder / "review.md"
    # Nothing committed since the last review (`gate` on an item stopped at findings): review the whole diff again.
    again = bool(state["reviewer_session"] and state["reviewed_sha"] and state["reviewed_sha"] != state["gated_sha"])
    if previous.exists():
        previous.replace(folder / "review-previous.md")
    logs = sorted(path.name for path in folder.glob("gate-*.log"))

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
    request = _write(sq, key, "review-request.md", text(again))
    # A re-review that cannot resume its session runs fresh: that reviewer never saw the earlier diff.
    full = _write(sq, key, "review-request-full.md", text(False)) if again else None
    stop = _run_reviewer(p, sq, key, request, state["reviewer_session"] if again else None,
                         level=item["risk"], full=full)
    state = p.state.load(key)
    if (folder / "review.md").exists():
        state["reviewed_sha"] = state["gated_sha"]
    else:   # infra or quota stop: the session may be gone and nothing was reviewed, so the next review starts fresh
        state["reviewed_sha"] = state["reviewer_session"] = state["reviewer_session_harness"] = None
    p.state.save(key, state)
    return stop


def _run_reviewer(p: Ports, sq: Squad, key: str, request: str, session: str | None,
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
    written = runs_dir(sq, key) / "review.md"
    if not written.exists():
        return Stop(key, "blocked", "reviewer wrote no review.md")
    before = written.with_name("review-previous.md")
    if has_findings(written.read_text(encoding="utf-8"), before.read_text(encoding="utf-8") if before.exists() else ""):
        return Stop(key, "findings", f"runs/{key}/review.md")
    return None
