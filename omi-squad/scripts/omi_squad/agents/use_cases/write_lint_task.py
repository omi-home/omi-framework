"""`runs/<KEY>/lint.json`: the task omi-lint judges the engineer's change against."""
import json

from ...shared.domain.lint_task import lint_task
from ...shared.domain.squad import Squad
from ..ports import Ports


def _excused(p: Ports, key: str) -> list[str]:
    """The files of the findings planned for this item, joined to those remembered in its state. A later gate
    must still excuse the loss a finding asked for, even when collect has dismissed it as already fixed or
    fix_round released it at max_attempts."""
    planned = [f["file"] for f in p.board.finding("list", "--item", key, "--status", "planned")
               if f.get("fixed_by") == key]
    state = p.state.load(key)
    saved = state.get("excused_files") or []
    excused = list(dict.fromkeys([*saved, *planned]))
    if excused != saved:
        state["excused_files"] = excused
        p.state.save(key, state)
    return excused


def write_lint_task(p: Ports, sq: Squad, key: str) -> None:
    task = lint_task(sq, p.board.show(key), _excused(p, key), p.repos.repo_of)
    p.files.write(key, "lint.json", json.dumps(task, indent=2) + "\n")
