"""Acceptance criteria of a feature: its linked plan's Acceptance criteria, else its linked spec's, else the plan's Goal
and Global Constraints, else a fallback row."""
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
    """Extract criteria from a linked plan's `## Acceptance criteria` (a plan that covers part of its spec names the
    criteria it covers), else from the linked spec, else from the plan's Goal and Global Constraints.
    `read(rel_path)` is a linked document's text, None when it is not a file."""
    entries: list[tuple[str, str]] = []
    plans = [(plan, read(plan)) for plan in _feature_links(feature, "plan")]
    for plan, text in plans:
        values = _bullets(_section(text, "Acceptance criteria")) if text is not None else []
        if values:
            entries = [(value, f"{plan}:Acceptance criteria") for value in values]
            break
    for spec in _feature_links(feature, "spec") if not entries else []:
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


def merge_equal(rows: list[dict]) -> list[dict]:
    """The first row of each (source, text): a criterion two features share is checked once. It keeps its first
    `feature` and gains `features`, all of them in order. A fallback row (source `none`) names its own feature and is
    never merged."""
    first: dict[tuple[str, str], dict] = {}
    kept = []
    for row in rows:
        same = first.get((row["source"], row["text"])) if row["source"] != "none" else None
        if same is None:
            same = first[(row["source"], row["text"])] = {**row, "features": [row["feature"]]}
            kept.append(same)
        elif row["feature"] not in same["features"]:
            same["features"].append(row["feature"])
    return kept


def with_deleted_rows(criteria: list[dict], rows: list[dict], known: set[str], texts: dict[str, str],
                      sources: dict[str, str]) -> list[dict]:
    """Give a deleted feature's row id to the first criterion sharing its source and text. Only `id` changes."""
    # shortcut: a row gives its id to one criterion at most, and only when its source is in criteria.md; a PASS row
    # carried over from an older run has no source there, so its id goes to nobody and the other feature stays
    # `in_review` for main to close by hand; keep the source in the report when that happens for real.
    result = [dict(crit) for crit in criteria]
    row_ids = {row["id"] for row in rows}
    for row in rows:
        if row["id"].rsplit(".", 1)[0] in known:
            continue
        source = sources.get(row["id"])
        if not source or source == "none":
            continue
        text = " ".join((row.get("text") or texts.get(row["id"], "")).split())
        if not text:
            continue
        for crit in result:
            if crit["id"] not in row_ids and crit["source"] == source and \
                    " ".join(crit["text"].split()) == text:
                crit["id"] = row["id"]
                break
    return result
