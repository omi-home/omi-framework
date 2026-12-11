"""Task packet `runs/<KEY>/task.md` and its `context/`: everything the engineer needs, written by script only.

Main never adds to the packet (spec 6.6). Paths in the packet are container paths (/runs/<KEY>/..., /ws/<repo>).
"""
from pathlib import Path

from ...shared.domain.errors import SquadError
from ...shared.domain.paths import runs_dir
from ...shared.domain.squad import Squad
from ..domain.packet_text import _finding_line, _links, design_feature, design_paths, plan_sections
from ..ports import Ports

REPORT_TEMPLATE = Path(__file__).resolve().parents[4] / "templates" / "report.md"


def check_design(p: Ports, sq: Squad, item: dict) -> None:
    """Each design folder of the item must be approved on the board and unchanged since."""
    for feature in dict.fromkeys(design_feature(path).as_posix() for path in design_paths(item)):
        try:
            p.board.require_approved("design", feature)
        except SquadError as exc:
            raise SquadError(f"{item['key']}: {exc}") from None


def _copy_context(p: Ports, root, items: list[dict], context) -> list:
    """Spec, plan and design of the task and its feature; returns container paths of what was copied."""
    from pathlib import Path as _Path
    root = _Path(root)
    context = _Path(context)
    if p.files.exists(context):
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
    if designs and p.files.exists(system):
        dest = context / "design" / "design-system.md"
        p.files.copy_file(system, dest)
        copied.append(dest)
    return copied


def _findings(p: Ports, key: str) -> list[dict]:
    """Findings already planned for this item (a rebuild), else open matches on its own files, now planned."""
    planned = [f for f in p.board.finding("list", "--item", key, "--status", "planned") if f["fixed_by"] == key]
    if planned:
        return planned
    matched = p.board.finding("match", key)
    if matched:
        p.board.finding("plan", *[f["key"] for f in matched], "--item", key)
    return matched


def build(p: Ports, sq: Squad, key: str, branch: str) -> Path:
    item = p.board.show(key)   # dispatch has already run check_design
    parent = p.board.show(item["parent"]) if item["parent"] else None
    runs = runs_dir(sq, key)
    runs.mkdir(parents=True, exist_ok=True)
    copied = _copy_context(p, sq.root, [item] + ([parent] if parent else []), runs / "context")
    plan_text = ""
    for target in _links(item, "plan")[:1]:
        source = sq.root / target
        plan_text = source.read_text(encoding="utf-8") if source.is_file() else ""
    findings = _findings(p, key)
    report = f"/runs/{key}/report.md"
    out = [f"# {key}: {item['title']}", "",
           f"Branch: {branch} (already checked out in {'/ws/' + item['repo'] if item['repo'] else '/ws'})", "",
           "## Task", "", (item.get("body") or "").strip(), "",
           "## Global Constraints", "", plan_sections(plan_text)["Global Constraints"] or "(none)", ""]
    if findings:
        out += ["## Also fix", "", *map(_finding_line, findings), "",
                'Fix each in its own commit "fix: ... (F-n)", or write "Ruling: skip F-n <reason>" in the report.', ""]
    context = [f"- /runs/{key}/{p2.relative_to(runs).as_posix()}" for p2 in copied] or ["(none)"]
    out += ["## Context", "", *context, "",
            "## Report", "", REPORT_TEMPLATE.read_text(encoding="utf-8").replace("{report}", report).strip(), ""]
    path = runs / "task.md"
    path.write_text("\n".join(out), encoding="utf-8", newline="\n")
    return path
