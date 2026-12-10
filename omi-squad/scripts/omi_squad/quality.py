"""Build written acceptance criteria for features included in a release."""
import re
import subprocess
from pathlib import Path

from . import release
from .packet import plan_sections


def _section(text: str, name: str) -> str:
    match = re.search(rf"^## {re.escape(name)}\s*$(.*?)(?=^## |^---\s*$|^### |\Z)", text, re.M | re.S)
    return match.group(1).strip() if match else ""


def _bullets(text: str) -> list[str]:
    return [match.group(1).strip() for match in re.finditer(r"^\s*[-*+]\s+(.+?)\s*$", text, re.M)]


def _feature_links(feature: dict, kind: str) -> list[str]:
    return [link["target"] for link in feature.get("links", []) if link["kind"] == kind]


def criteria_for(root: Path, feature: dict) -> list[dict]:
    """Extract criteria from a linked spec, falling back to the linked plan."""
    root = Path(root)
    entries: list[tuple[str, str]] = []
    for spec in _feature_links(feature, "spec"):
        path = root / spec
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        section = _section(text, "Acceptance criteria")
        if section:
            entries = [(value, f"{spec}:Acceptance criteria") for value in _bullets(section)]
            if entries:
                break
        if not entries:
            success = _section(text, "Success")
            goals = _section(text, "Goals")
            success_values = _bullets(success) if _bullets(success) else ([success] if success else [])
            entries = ([(value, f"{spec}:Success") for value in success_values] +
                       [(value, f"{spec}:Goals") for value in _bullets(goals)])
            if entries:
                break
    if not entries:
        for plan in _feature_links(feature, "plan"):
            path = root / plan
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            goal = re.search(r"^\*\*Goal:\*\*\s*(.+?)\s*$", text, re.M)
            if goal:
                entries.append((goal.group(1), f"{plan}:Goal"))
            entries.extend((value, f"{plan}:Global Constraints")
                           for value in _bullets(plan_sections(text)["Global Constraints"]))
            if entries:
                break
    if not entries:
        entries = [("no written criteria", "none")]
    return [{"id": f"{feature['key']}.{index}", "feature": feature["key"], "text": text, "source": source}
            for index, (text, source) in enumerate(entries, 1)]


def _commits_after(host: Path, tag: str | None, folder: str | None) -> bool:
    args = ["git", "-C", str(host), "log", "--format=%H", *([f"{tag}..HEAD"] if tag else ["HEAD"])]
    if folder:
        args += ["--", folder]
    return bool(subprocess.run(args, capture_output=True, text=True, check=True).stdout.strip())


def features_since(sq, board, repo: str) -> list[dict]:
    """Return done feature-like items with a merged task commit after the relevant release tag."""
    host = Path(sq.root) / repo
    items = board.call("list", "--status", "done", "--repo", repo)
    features = [item for item in items if item.get("kind") in ("feature", "nfr", "change")
                and item.get("status") == "done"]
    tasks = [item for item in items if item.get("kind") == "task" and item.get("status") == "done"]
    units = release._plugins(host)
    result = []
    for feature in features:
        linked_tasks = [task for task in tasks if task.get("parent") == feature["key"]]
        if units is None:
            tag = release._last_tag(host, "v*")
            if linked_tasks and _commits_after(host, tag, None):
                result.append(feature)
            continue
        paths = [link["target"] for link in feature.get("links", []) if link.get("kind") == "file"]
        owning = next((unit for unit in units if any(p == unit["folder"] or p.startswith(unit["folder"] + "/")
                                                       for p in paths)), None)
        if owning and linked_tasks and _commits_after(host, owning["last"], owning["folder"]):
            result.append(feature)
    return result


def write_criteria(path: Path, rows: list[dict]) -> None:
    Path(path).write_text("".join(f"- {row['id']}: {row['text']} (from {row['source']})\n" for row in rows),
                          encoding="utf-8", newline="\n")
