"""Task packet `runs/<KEY>/task.md` and its `context/`: everything the engineer needs, written by script only.

Main never adds to the packet (spec 6.6). Paths in the packet are container paths (/runs/<KEY>/..., /ws/<repo>).
"""
import re
import shutil
from pathlib import Path, PurePosixPath

from .shared.adapters.board_client import BoardClient
from .shared.adapters.settings_file import PLUGIN_DIR
from .shared.domain.errors import SquadError

SECTIONS = ("Global Constraints", "Review Focus")
REPORT_TEMPLATE = PLUGIN_DIR / "templates" / "report.md"


def runs_dir(root: Path, key: str) -> Path:
    return Path(root) / ".omi" / "squad" / "runs" / key


def plan_sections(plan_text: str) -> dict[str, str]:
    found = {name: "" for name in SECTIONS}
    for name in SECTIONS:
        m = re.search(rf"^## {re.escape(name)}\s*$(.*?)(?=^## |^---\s*$|^### |\Z)", plan_text, re.M | re.S)
        if m:
            found[name] = m.group(1).strip()
    return found


def _links(item: dict, kind: str) -> list[str]:
    return [link["target"] for link in item["links"] if link["kind"] == kind]


def design_paths(item: dict) -> list[str]:
    return _links(item, "design")


def _design_feature(path: str) -> PurePosixPath:
    """docs/design/<feature> or docs/design/<feature>/<screen>.html -> docs/design/<feature>."""
    parts = PurePosixPath(path).parts
    if len(parts) < 3 or parts[:2] != ("docs", "design"):
        raise SquadError(f"design path '{path}' is not under docs/design/<feature>/")
    return PurePosixPath(*parts[:3])


def check_design(root: Path, item: dict, board: BoardClient) -> None:
    """Each design folder of the item must be approved on the board and unchanged since."""
    for feature in dict.fromkeys(_design_feature(path).as_posix() for path in design_paths(item)):
        try:
            board.require_approved("design", feature)
        except SquadError as exc:
            raise SquadError(f"{item['key']}: {exc}") from None


def _copy_context(root: Path, items: list[dict], context: Path) -> list[str]:
    """Spec, plan and design of the task and its feature; returns container paths of what was copied."""
    if context.exists():
        shutil.rmtree(context)
    copied = []
    for kind in ("spec", "plan"):
        for target in dict.fromkeys(t for item in items for t in _links(item, kind)):
            source = Path(root) / target
            if source.is_file():
                dest = context / kind / source.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, dest)
                copied.append(dest)
    designs = dict.fromkeys(_design_feature(p) for item in items for p in design_paths(item))
    for feature in designs:
        dest = context / "design" / feature.name
        shutil.copytree(Path(root) / feature, dest, ignore=shutil.ignore_patterns("approved"))   # legacy marker
        copied += sorted(p for p in dest.rglob("*") if p.is_file())
    system = Path(root) / "docs" / "design" / "design-system.md"
    if designs and system.exists():
        shutil.copy2(system, context / "design" / "design-system.md")
        copied.append(context / "design" / "design-system.md")
    return copied


def _findings(board: BoardClient, key: str) -> list[dict]:
    """Findings already planned for this item (a rebuild), else open matches on its own files, now planned."""
    planned = [f for f in board.finding("list", "--item", key, "--status", "planned") if f["fixed_by"] == key]
    if planned:
        return planned
    matched = board.finding("match", key)
    if matched:
        board.finding("plan", *[f["key"] for f in matched], "--item", key)
    return matched


def _finding_line(f: dict) -> str:
    lines = f"L{f['line_start']}" + (f"-{f['line_end']}" if f["line_end"] else "")
    where = "/".join(p for p in (f["repo"], f["file"]) if p)
    return f"- {f['key']} {where}:{lines} {f['severity']}: {f['text']}"


def build(root: Path, board: BoardClient, key: str, branch: str) -> Path:
    item = board.show(key)   # dispatch has already run check_design
    parent = board.show(item["parent"]) if item["parent"] else None
    runs = runs_dir(root, key)
    runs.mkdir(parents=True, exist_ok=True)
    copied = _copy_context(root, [item] + ([parent] if parent else []), runs / "context")
    plan_text = ""
    for target in _links(item, "plan")[:1]:
        source = Path(root) / target
        plan_text = source.read_text(encoding="utf-8") if source.is_file() else ""
    findings = _findings(board, key)
    report = f"/runs/{key}/report.md"
    out = [f"# {key}: {item['title']}", "",
           f"Branch: {branch} (already checked out in {'/ws/' + item['repo'] if item['repo'] else '/ws'})", "",
           "## Task", "", (item.get("body") or "").strip(), "",
           "## Global Constraints", "", plan_sections(plan_text)["Global Constraints"] or "(none)", ""]
    if findings:
        out += ["## Also fix", "", *map(_finding_line, findings), "",
                'Fix each in its own commit "fix: ... (F-n)", or write "Ruling: skip F-n <reason>" in the report.', ""]
    context = [f"- /runs/{key}/{p.relative_to(runs).as_posix()}" for p in copied] or ["(none)"]
    out += ["## Context", "", *context, "",
            "## Report", "", REPORT_TEMPLATE.read_text(encoding="utf-8").replace("{report}", report).strip(), ""]
    path = runs / "task.md"
    path.write_text("\n".join(out), encoding="utf-8", newline="\n")
    return path
