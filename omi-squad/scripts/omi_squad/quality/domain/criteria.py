"""Acceptance criteria of a feature: from its linked spec, else its linked plan (its Acceptance criteria, else Goal and Global Constraints), else a fallback row."""
import re
from collections.abc import Callable

from ...agents.domain.packet_text import plan_sections


def _section(text: str, name: str) -> str:
    match = re.search(rf"^## {re.escape(name)}\s*$(.*?)(?=^## |^---\s*$|^### |\Z)", text, re.M | re.S)
    return match.group(1).strip() if match else ""


def _bullets(text: str) -> list[str]:
    """Bullets of a section; a bullet continues over the indented non-blank, non-bullet lines under it."""
    out: list[list[str]] = []
    open_bullet = False
    for line in text.splitlines():
        bullet = re.match(r"^\s*[-*+]\s+(.+?)\s*$", line)
        if bullet:
            out.append([bullet.group(1)])
            open_bullet = True
        elif open_bullet and line.strip() and line[0].isspace():
            out[-1].append(line.strip())
        else:
            open_bullet = False
    return [" ".join(parts) for parts in out]


def _feature_links(feature: dict, kind: str) -> list[str]:
    return [link["target"] for link in feature.get("links", []) if link["kind"] == kind]


def criteria_for(feature: dict, read: Callable[[str], str | None]) -> list[dict]:
    """Extract criteria from a linked spec, falling back to the linked plan (its `## Acceptance criteria` before its Goal). `read(rel_path)` is a linked
    document's text, None when it is not a file."""
    entries: list[tuple[str, str]] = []
    for spec in _feature_links(feature, "spec"):
        text = read(spec)
        if text is None:
            continue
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
    plans = [(plan, read(plan)) for plan in _feature_links(feature, "plan")] if not entries else []
    for plan, text in plans:
        values = _bullets(_section(text, "Acceptance criteria")) if text is not None else []
        if values:
            entries = [(value, f"{plan}:Acceptance criteria") for value in values]
            break
    if not entries:
        for plan, text in plans:
            if text is None:
                continue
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
