"""Build written acceptance criteria for features included in a release."""
import re
import json
import subprocess
from pathlib import Path

from . import release
from .packet import plan_sections, runs_dir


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


def _merged_after(root: Path, host: Path, task: dict, tag: str | None) -> bool:
    state_path = runs_dir(root, task["key"]) / "state.json"
    if not state_path.is_file():
        return False
    try:
        merge = json.loads(state_path.read_text(encoding="utf-8")).get("merge_result", {})
    except (OSError, ValueError):
        return False
    sha = merge.get("detail") if merge.get("kind") == "merged" else None
    if not sha:
        return False
    if tag is None:
        return True
    return subprocess.run(["git", "-C", str(host), "merge-base", "--is-ancestor", sha, tag],
                          capture_output=True).returncode != 0


def features_since(sq, board, repo: str) -> list[dict]:
    """Return done feature-like items with a merged task commit after the relevant release tag."""
    root = Path(sq.root)
    host = root / repo
    items = board.call("list", "--status", "done", "--repo", repo)
    features = [item for item in items if item.get("kind") in ("feature", "nfr", "change")
                and item.get("status") == "done"]
    tasks = [item for item in items if item.get("kind") in ("task", "bug", "chore")
             and item.get("status") == "done"]
    units = release._plugins(host)
    result = []
    for feature in features:
        linked_tasks = [task for task in tasks if task.get("parent") == feature["key"]]
        if units is None:
            tag = release._last_tag(host, "v*")
            if any(_merged_after(root, host, task, tag) for task in linked_tasks):
                result.append(feature)
            continue
        for task in linked_tasks:
            task_state = runs_dir(root, task["key"]) / "state.json"
            try:
                merge = json.loads(task_state.read_text(encoding="utf-8")).get("merge_result", {})
            except (OSError, ValueError):
                continue
            sha = merge.get("detail") if merge.get("kind") == "merged" else None
            if not sha:
                continue
            owner = next((unit for unit in units if unit["last"] and subprocess.run(
                ["git", "-C", str(host), "merge-base", "--is-ancestor", sha, unit["last"]],
                capture_output=True).returncode == 0), None)
            if owner:
                continue
            if any(unit["last"] is None for unit in units):
                result.append(feature)
                break
    return result


def write_criteria(path: Path, rows: list[dict]) -> None:
    Path(path).write_text("".join(f"- {row['id']}: {row['text']} (from {row['source']})\n" for row in rows),
                          encoding="utf-8", newline="\n")
