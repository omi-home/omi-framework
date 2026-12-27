"""What omi-lint refuses goes back to the engineer's session before the gate, uncounted."""
import json

from . import fix_round as fix_round_use
from .review import write
from ..domain.findings import _numbered
from ..domain.lint_result import line, returnable
from ..domain.stops import Stop
from ..ports import Ports
from ...agents.domain.report import parse_report
from ...shared.domain.squad import Squad
from ...shared.domain.squad_core import lint_command

LINT_RETURNS = 2   # per gate round; what is left after them is the gate's to refuse, and counted there
RESULT_FILE = "lint-result.json"   # written by agent_run when an engineer's run ends


def _take_violations(p: Ports, key: str) -> list[dict]:
    """What the last engineer's run left to fix. Its result is removed, so it is never read twice."""
    text = p.runs.read(key, RESULT_FILE)
    p.runs.remove(key, RESULT_FILE)
    report = parse_report(p.runs.read(key, "report.md") or "")
    if text is None or report["status"] != "DONE":
        return []
    return returnable(json.loads(text), report["rulings"])


def return_lint(p: Ports, sq: Squad, key: str, nudge, profile: str | None = None) -> Stop | None:
    """Resume the engineer on its run's violations, at most `LINT_RETURNS` times. `nudge` is run_task's
    `_nudge_no_report`, `profile` as there. None: on to the gate."""
    for _ in range(LINT_RETURNS):
        violations = _take_violations(p, key)
        if not violations:
            return None
        message = write(p, key, _numbered(set(p.runs.names(key, "*")), "lint"), "\n".join([
            f"omi-lint refuses the change. Nothing is counted yet: fix these, commit, and write "
            f"/runs/{key}/report.md again in full.",
            *(f"- {line(v)}" for v in violations),
            f"Check with: {lint_command(key)}"]) + "\n")
        stop = fix_round_use.fix_round(p, sq, key, message, count=False, profile=profile)
        if not (stop and stop.kind in ("quota", "infra")):   # a usage limit or infra cut-off is not a return
            state = p.state.load(key)
            state["lint_returns"] = state.get("lint_returns", 0) + 1
            p.state.save(key, state)
        stop = nudge(p, sq, key, stop, profile=profile)
        if stop:
            return stop
    p.runs.remove(key, RESULT_FILE)   # an auto-added file runs the gate again with no engineer's run in between
    return None
