"""Task packet `runs/<KEY>/task.md` and its `context/`: everything the engineer needs, written by script only.

Main never adds to the packet (spec 6.6). Paths in the packet are container paths (/runs/<KEY>/..., /ws/<repo>).
"""
import re
from pathlib import PurePath

from ...shared.domain.errors import SquadError
from ...shared.domain.kinds import is_group
from ...shared.domain.paths import runs_dir
from ...shared.domain.squad import Squad
from ...shared.domain.squad_core import lint_command
from ..domain.packet_text import _finding_line, _links, design_feature, design_paths, layout, plan_sections, project_constraints
from ..ports import Ports
from .write_lint_task import write_lint_task


def check_design(p: Ports, sq: Squad, item: dict) -> None:
    """Each design folder of the item must be approved on the board and unchanged since."""
    for feature in dict.fromkeys(design_feature(path).as_posix() for path in design_paths(item)):
        try:
            p.board.require_approved("design", feature)
        except SquadError as exc:
            raise SquadError(f"{item['key']}: {exc}") from None


def _copy_context(p: Ports, sq: Squad, items: list[dict], key: str) -> list:
    """Spec, plan and design of the task and its feature into the run folder's `context/`; returns the host paths
    of what was copied."""
    root = sq.root
    context = runs_dir(sq, key) / "context"
    if p.files.exists(key, "context"):
        p.files.remove_tree(context)
    copied = []
    for kind in ("spec", "plan"):
        for target in dict.fromkeys(t for item in items for t in _links(item, kind)):
            source = root / target
            if p.files.is_file(source):
                dest = context / kind / source.name
                p.files.copy_file(source, dest)
                copied.append(dest)
    designs = dict.fromkeys(design_feature(p2) for item in items for p2 in design_paths(item))
    for feature in designs:
        dest = context / "design" / feature.name
        copied += p.files.copy_tree(root / feature, dest)
    system = root / "docs" / "design" / "design-system.md"
    if designs and p.files.is_file(system):
        dest = context / "design" / "design-system.md"
        p.files.copy_file(system, dest)
        copied.append(dest)
    return copied


def _findings(p: Ports, key: str) -> list[dict]:
    """Findings already planned for this item (a rebuild: task.md exists, never matches new ones), else open
    matches on its own files, now planned."""
    planned = [f for f in p.board.finding("list", "--item", key, "--status", "planned") if f["fixed_by"] == key]
    if planned or p.files.exists(key, "task.md"):
        return planned
    matched = p.board.finding("match", key)
    if matched:
        p.board.finding("plan", *[f["key"] for f in matched], "--item", key)
    return matched


def _unnamed(findings: list[dict], item: dict) -> list[dict]:
    """Planned findings the item's title or body does not name as a whole word; they stay planned."""
    text = "\n".join((item.get("title") or "", item.get("body") or ""))
    return [f for f in findings
            if re.search(rf"(?<![\w-]){re.escape(f['key'])}(?![\w-])", text) is None]


def _project_constraints(p: Ports, sq: Squad) -> str:
    """The `## Project Constraints` section, read from the workspace at each build; a file gone, blank or not UTF-8
    since the settings were loaded stops the build instead of a packet without the rules."""
    rel = sq.constraints or ""
    try:
        text = project_constraints(p.files.read_workspace(rel) or "")
    except UnicodeDecodeError:
        raise SquadError(f"{rel}: project constraints file not UTF-8 at packet build") from None
    if not text.strip():
        raise SquadError(f"{rel}: project constraints file missing or blank at packet build")
    return text.strip("\n")


def build(p: Ports, sq: Squad, key: str, branch: str) -> PurePath:
    """Write `runs/<KEY>/task.md` and `lint.json`; returns the host path of `task.md`."""
    item = p.board.show(key)   # dispatch has already run check_design
    parent = p.board.show(item["parent"]) if item["parent"] else None
    group = parent if parent and is_group(parent) else None
    if group:
        feature = p.board.show(group["parent"]) if group.get("parent") else None
    else:
        feature = parent
    runs = runs_dir(sq, key)
    copied = _copy_context(p, sq, [i for i in (item, group, feature) if i], key)
    plan_text = ""
    for target in _links(item, "plan")[:1]:
        plan_text = p.files.read_workspace(target) or ""
    findings = _unnamed(_findings(p, key), item)
    report = f"/runs/{key}/report.md"
    out = [f"# {key}: {item['title']}", "",
           f"Branch: {branch} (already checked out in {'/ws/' + item['repo'] if item['repo'] else '/ws'})", ""]
    if group:
        out += [f"## Part of {group['key']}: {group['title']}", "",
                (group.get("body") or "").strip(), "",
                f"The text above introduces all parts of {group['key']}. Your task is only the part below.", ""]
    out += ["## Task", "", (item.get("body") or "").strip(), ""]
    if item.get("files"):
        out += ["## Files", "", "The gate checks this list; it wins over a Files block in the task text above.", "",
                *[f"- {f['action']}: {f['path']}" for f in item["files"]], "",
                "Commit, then run this. One kind of line may stay: an uncollected-test line, which only main can "
                "fix. A file outside Files is excused by \"Ruling: <path> <reason>\" in the report, a comment the "
                "change made wrong by \"Ruling: comment <path> <reason>\": write the report first, then run this "
                "until it exits 0. Never edit .omi/omi-setting.json or an unrelated file to clear a line:",
                lint_command(key), ""]
    declared = layout(sq.apps, item.get("repo"))
    if declared:
        out += ["## Layout", "", declared, ""]
    if sq.constraints:
        out += ["## Project Constraints", "",
                "These hold for every task. When one contradicts the task or the Global Constraints, "
                "do not choose: finish with `Status: NEEDS_DECISION` and quote both lines, "
                "with your recommended answer.", "",
                _project_constraints(p, sq), ""]
    out += ["## Global Constraints", "", plan_sections(plan_text)["Global Constraints"] or "(none)", ""]
    if findings:
        out += ["## Also fix", "", *map(_finding_line, findings), "",
                'First check that the code a finding describes is still there. When it is gone, change nothing '
                'for it and write "Ruling: skip F-n already fixed" in the report.',
                'Fix each in its own commit with "(F-n)" in the subject. The type fits the change: "fix:" only when '
                'behaviour changes, else "refactor:", "test:" or "docs:". Or write "Ruling: skip F-n <reason>" in the '
                'report.',
                'If a fix needs a file outside this task\'s Files, do not touch that file: '
                'write "Ruling: skip F-n outside Files: <path>" instead.', ""]
    context = [f"- /runs/{key}/{p2.relative_to(runs).as_posix()}" for p2 in copied] or ["(none)"]
    out += ["## Context", "", *context, "",
            "## Report", "", p.templates.text("", "report.md").replace("{report}", report).strip(), ""]
    p.files.write(key, "task.md", "\n".join(out))
    write_lint_task(p, sq, key)
    return runs / "task.md"
