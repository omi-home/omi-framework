"""The task review: a reviewer of the task's risk on the gated diff, resumed on a re-review."""
import re
import shlex

from ..domain.findings import FINDING, new_findings, repeated_files, unread_verdict
from ..domain.lint_result import removed_comment_lines, review_lines, untested_lines
from ..domain.stops import Stop
from ..ports import Ports
from ...agents.domain.report import parse_report
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad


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
        p.runs.append(key, "summary.md", "\nreview: skipped, patch unchanged since the last passed review\n")
        return None
    # Nothing committed since the last review (`gate` on an item stopped at findings, or a fix round that only
    # answered them): review the whole diff again. Compare patches, not shas: a rebase alone changes
    # gated_sha. A state written before `reviewed_read_patch_id` existed falls back to the sha comparison.
    read_patch = state.get("reviewed_read_patch_id", state.get("reviewed_patch_id"))
    if read_patch is not None:
        changed = read_patch != state.get("gated_patch_id")
    else:
        changed = state["reviewed_sha"] != state["gated_sha"]
    again = bool(state["reviewer_session"] and state["reviewed_sha"] and changed)
    if p.runs.exists(key, "review.md"):
        p.runs.move(key, "review.md", "review-previous.md")
    logs = p.runs.names(key, "gate-*.log")
    fixes = [int(m.group(1)) for n in p.runs.names(key, "fix-*.md") if (m := re.fullmatch(r"fix-(\d+)\.md", n))]
    # A reviewed head with no passed patch is a review that stopped at findings. When main answered them without a
    # new commit, the fresh reviewer needs those findings and the answer too. So does the one after a re-review that
    # ended at infra or quota, which cleared the reviewed head.
    unchanged = ((read_patch is None and state["reviewed_sha"] == state["gated_sha"])
                 or (read_patch is not None and read_patch == state.get("gated_patch_id"))) \
        and state.get("reviewed_patch_id") is None
    died = state["reviewed_sha"] is None and p.runs.exists(key, "review-previous.md")
    answered = bool(fixes and (unchanged or died))

    proof = parse_report(p.runs.read(key, "report.md") or "")["proof"] or ["none given"]

    def text(since: bool) -> str:
        if since:
            base = p.git.run(hub_path(sq, item["repo"]), "merge-base", state["reviewed_sha"],
                             state["gated_sha"], check=False)
            if base == state["reviewed_sha"]:
                # Limit the re-review diff to the task's Files: reviewed_sha..HEAD also holds other
                # tasks' commits that landed on the base since (a running task holds its Files' locks,
                # so no other task changes them and the limit stays exact).
                quoted = [shlex.quote(f["path"]) for f in item.get("files") or []]
                diff = f"git diff {state['reviewed_sha']}..HEAD" + (f" -- {' '.join(quoted)}" if quoted else "")
                suffix = (f" (changes since your last review in this task's Files; when that commit is unknown here, "
                          f"read the whole diff: `git diff origin/{sq.base_branch}...HEAD`)")
            else:
                diff = f"git range-diff origin/{sq.base_branch} {state['reviewed_sha']} HEAD"
                suffix = (" (the branch was rebased since your last review: commits marked `=` you have read; "
                          "read each one marked `!` or `>` with `git show <sha>`; when the old commit is unknown "
                          f"here, read the whole diff: `git diff origin/{sq.base_branch}...HEAD`)")
        else:
            diff = f"git diff origin/{sq.base_branch}...HEAD"
            suffix = ""
        lines = [f"# Review request: {key} {item['title']}", "",
                 f"Repository: /ws/{item['repo']} (branch task/{key} checked out)",
                 f"Diff to review: `{diff}`" + suffix,
                 f"Task packet: /runs/{key}/task.md",
                 "Gate logs (tests already ran; do not re-run them): "
                  + (", ".join(f"/runs/{key}/{n}" for n in logs) or "none"), ""]
        if sq.constraints:
            lines.insert(5, "The packet's Project Constraints and Global Constraints bind this diff: a break of one is a `risk`; "
                         "where the two contradict each other, write a `q` that quotes both lines. A `q` never carries "
                         "the `outside Files:` marker.")
        if again or answered:
            lines += [f"Your previous findings: /runs/{key}/review-previous.md. Mark each as fixed or still open "
                      "in a `## Previous findings` section after the findings, just before the last line "
                      "`Verdict: ...`, in the form `- fixed: <finding line>` or `- open: <finding line>`, "
                      "and repeat each still-open one as a finding line outside it: inside that "
                      "section, only lines restating a previous finding are ignored.", ""]
            if fixes:
                lines += [f"Main's answer to them: /runs/{key}/fix-{max(fixes)}.md. A question answered there, or a "
                          "finding main rejects there with a reason, is closed: mark it fixed and do not repeat it.",
                          ""]
        if linted := review_lines(state.get("lint_groups")):
            lines += [*linted, ""]
        if places := untested_lines(state.get("untested", [])):
            lines += [*places, ""]
        if removed := removed_comment_lines(state.get("ruled_comments", [])):
            lines += [*removed, ""]
        lines += ["Engineer's proof that tests fail without the code (do not rerun it; a new check, limit, permission "
                  "or error branch without proof is a `risk`):", *(f"- {line}" for line in proof), ""]
        lines += [f"Write /runs/{key}/review.md in the review skill's quick format, one finding per line:",
                  "`<file>:L<a>[-<b>]: <bug|risk|nit|q>: <text>`, or `No findings.`"]
        return "\n".join(lines) + "\n"
    p.agents.refresh_packet(key)
    request = write(p, key, "review-request.md", text(again))
    # A re-review that cannot resume its session runs fresh: that reviewer never saw the earlier diff.
    full = write(p, key, "review-request-full.md", text(False)) if again else None
    stop = run_reviewer(p, sq, key, request, state["reviewer_session"] if again else None,
                         level=item["risk"], full=full)
    state = p.state.load(key)
    if p.runs.exists(key, "review.md"):
        state["reviewed_sha"] = state["gated_sha"]
        # The patch the reviewer read, kept beside reviewed_sha (also on a findings stop): the next
        # review tells a rebase alone from a real change by patch, not by sha.
        state["reviewed_read_patch_id"] = state.get("gated_patch_id")
    else:   # infra or quota stop: the session may be gone and nothing was reviewed, so the next review starts fresh
        state["reviewed_sha"] = state["reviewer_session"] = state["reviewer_session_harness"] = None
        state["reviewed_read_patch_id"] = None
    # A passed review stamps the gated patch; any stop unstamps it so the next review runs fresh.
    # Fresh findings only partly recorded (state['nits_pending']) must retry next review, not be skipped.
    if stop is None and not state.get("nits_pending"):
        state["reviewed_patch_id"] = state.get("gated_patch_id")
    else:
        state["reviewed_patch_id"] = None
    state.pop("nits_pending", None)
    p.state.save(key, state)
    return stop


def _findings_stop(key: str, text: str, previous: str) -> Stop:
    """A findings stop naming review.md; a risk or bug in a file of the previous review names the file."""
    detail = f"runs/{key}/review.md"
    if files := repeated_files(text, previous):
        detail += f"; risks again in {', '.join(files)}: ask first whether the mechanism can go"
    return Stop(key, "findings", detail)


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
    if unread_verdict(written, previous):
        return _findings_stop(key, written, previous)
    # A `q` always stops, with or without the outside-Files marker.
    if any(severity == "q" for severity, _ in findings):
        return _findings_stop(key, written, previous)
    # A finding whose line says `outside Files:` is work beyond this task's Files: record it like a
    # nit (verbatim, dedup) and never stop (OMI-283). Any other non-nit stops at findings.
    # `finding add --from` without --file refuses a file-less line, so it stops like a risk.
    if any(severity == "nit" or "outside Files:" in line
           for severity, line in findings
           if (m := FINDING.match(line)) and not m.group(1)):
        return _findings_stop(key, written, previous)
    if any(severity != "nit" and "outside Files:" not in line for severity, line in findings):
        return _findings_stop(key, written, previous)
    if findings:
        state = p.state.load(key)
        recorded = [*state.get("nits_recorded", [])]
        # Lines with empty text (stripped to `a.go:L1: nit:`) match FINDING only with a trailing space,
        # and the board silently skips them: never record them, or the returned keys would be matched
        # to the wrong lines and the dropped line would pend on every review. `match(line + " ")` also
        # matches a real line; the text after it is what separates the two. Only recording is filtered:
        # an empty-text bug/risk/q already stopped above, so none reaches here.
        fresh_pairs = [(sev, line) for sev, line in findings
                       if line not in recorded
                       and (m := FINDING.match(line + " ")) and (line + " ")[m.end():].strip()]
        if fresh_pairs:
            fresh = [line for _, line in fresh_pairs]
            p.runs.write(key, "nits.md", "\n".join(fresh) + "\n")
            added = p.board.finding("add", "--item", key, "--from", p.runs.path(key, "nits.md")) or {}
            keys = added.get("keys") or []
            done = fresh_pairs[:len(keys)]
            if done:
                recorded.extend(line for _, line in done)
                state["nits_recorded"] = recorded
                outside_done = [k for (sev, _), k in zip(done, keys) if sev != "nit"]
                if outside_done:
                    state["outside_recorded"] = [*state.get("outside_recorded", []), *outside_done]
                p.state.save(key, state)
                n_out = sum(1 for sev, _ in done if sev != "nit")
                if n_out:
                    p.runs.append(key, "summary.md",
                                  f"\nreview: {len(done)} finding(s) recorded on the board ({n_out} outside Files)\n")
                else:
                    p.runs.append(key, "summary.md", f"\nreview: {len(done)} nit(s) recorded as findings\n")
            if len(keys) < len(fresh):
                # Not every fresh finding was recorded: next review retries them (review() must not stamp).
                state = p.state.load(key)
                state["nits_pending"] = True
                p.state.save(key, state)
    return None
