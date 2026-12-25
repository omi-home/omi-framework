"""Stops: where a pipeline ends, and which items wait for main (pure)."""
import re
from dataclasses import dataclass

from ...shared.domain.errors import SquadError

ACTIVE = ("running", "fixing", "gate", "review", "merging")
# stops that park the item; conflict/gate_fail only come from a `merge` of an item main queued from `waiting`
WAIT_FOR_MAIN = ("findings", "needs_decision", "blocked", "max_attempts", "infra", "conflict", "gate_fail", "stalled",
                 "scope", "uncollected", "locked")


@dataclass
class Stop:
    key: str
    kind: str     # merged | blocked | needs_decision | findings | max_attempts | infra | refused | sync | quota
    #               | conflict | gate_fail | suite_fail | stalled | scope | uncollected
    #               | locked
    detail: str
    sync: "Stop | None" = None   # a `sync` stop riding on a `merged` one (a refused per-merge host sync)


def needs_main(stop: Stop) -> bool:
    return stop.kind != "merged"


def auto_scope(path: str, files: list[str]) -> bool:
    """True when `path` is a test, doc or README file of a plugin that already has a path in `files`:
    under `<plugin>/tests/` or `<plugin>/docs/`, or `<plugin>/README.md`, where `<plugin>` is the first
    path segment. Everything else (code, CSS, JS, another plugin's files, a nested `tests/` or `docs/`
    folder deeper in a plugin) is False."""
    plugins = {f.split("/")[0] for f in files if "/" in f}
    plugin, _, rest = path.partition("/")
    return plugin in plugins and (rest.startswith("tests/") or rest.startswith("docs/") or rest == "README.md")


def uncollected_stop(key: str, paths: list[str]) -> Stop:
    """A new test file no verify command collects: stop for main (workspace config), naming the paths."""
    return Stop(key, "uncollected",
                f"{', '.join(paths)}; add them to a verify command in .omi/omi-setting.json")


def locked_stop(key: str, error: str, rerun: str) -> Stop:
    """A lock conflict (the board's `locked: <path> (<holder>), ...`): stop for main, naming the paths and
    their holders; `rerun` is the command the refused run named, to run once the holders have merged. Any other board error is not a
    lock conflict and is raised again."""
    if "locked: " not in error:
        raise SquadError(error)
    paths = error.split("locked: ", 1)[-1].strip()
    holders = list(dict.fromkeys(re.findall(r"\(([A-Z0-9]{2,10}-\d+)\)", paths)))
    if not holders:
        return Stop(key, "locked", paths)
    return Stop(key, "locked", f"{paths}; rerun `{rerun}` after {', '.join(holders)} merge")


def infra_resume(key: str, stage: str | None, round_file: str | None) -> str:
    """The command that resumes a task parked at an `infra` stop: `run` while it was running, `fix` with the
    round's own message while fixing (a numbered fix, gate-failure or conflict message), else `gate`, which
    recovers the work and resumes the engineer. Each starts with `omi_squad.py `."""
    if stage == "running":
        return f"omi_squad.py run {key}"
    if stage == "fixing" and round_file \
            and re.fullmatch(r"(fix|gate-fail|conflict)-\d+\.md", round_file):
        return f"omi_squad.py fix {key} .omi/squad/runs/{key}/{round_file}"
    return f"omi_squad.py gate {key}"


def stage_before_wait(item: dict, state: dict) -> str | None:
    """The item's stage, or for a waiting item the stage it stopped at (`state` is the item's run state)."""
    if item["stage"] == "waiting":
        return state.get("stage_before_wait")
    return item["stage"]


def waits_for_main(item: dict) -> bool:
    """Blocked, or parked at stage `waiting`: not running, but its sessions must survive. An item at stage
    `review` is running (a re-review in progress), whatever `last_stop` still says from the round before."""
    return item["status"] == "blocked" or item["stage"] == "waiting"
