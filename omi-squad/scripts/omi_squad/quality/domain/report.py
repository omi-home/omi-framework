"""acceptance.md: its rows (parse and render), criterion texts, and which PASS rows carry over to a re-run."""
import re
from collections.abc import Callable

RESULTS = ("PASS", "FAIL", "CANNOT_CHECK")
PARTIAL = "partial:"   # the header line of the report a run that did not finish left


def partial_line(text: str) -> str | None:
    """The whole line of a report that starts with `partial:`, None without one."""
    return next((line.strip() for line in text.splitlines() if line.strip().startswith(PARTIAL)), None)


def _with_partial(text: str, line: str) -> str:
    """Write `line` as the second line of a rendered report (after `develop: <sha>`)."""
    head, _, rest = text.partition("\n")
    return f"{head}\n{line}\n{rest}"


def _parse_row(line: str) -> dict | None:
    # Split on unescaped pipes only: a rendered cell escapes its own `|` as `\|`, so the raw
    # `line.split("|")` would cut a criterion containing `|` apart before unescaping.
    cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
    if len(cells) < 5 or cells[0] == "id" or set(cells[0]) <= {"-", " "}:
        return None
    result = cells[1].strip().upper()
    if result not in RESULTS:
        # F3: anything else (FAILED, Fail ❌, N/A) is not a pass; it is unverified.
        result = "CANNOT_CHECK"
    # F4: accepted is read from the evidence cell only (accept() writes it there).
    evidence = cells[2]
    accepted = evidence.removeprefix("accepted:").strip() if evidence.startswith("accepted:") else None
    # A 6th cell, when the rendered report stores it, is the criterion text the row was checked under.
    text = cells[5] if len(cells) > 5 else ""
    return {"id": cells[0], "feature": cells[0].rsplit(".", 1)[0] if "." in cells[0] else cells[0],
            "result": result, "evidence": evidence, "expected_vs_seen": cells[3] if len(cells) > 3 else "",
            "files": cells[4] if len(cells) > 4 else "", "accepted": accepted, "text": text}


def stand_in(row: dict) -> bool:
    """A PASS the agent got from a stand-in: its evidence starts with `not on real Docker:`."""
    return row["result"] == "PASS" and \
        row.get("evidence", "").lstrip("`* ").lower().startswith("not on real docker:")


def parse_report(text: str) -> list[dict]:
    """Parse an acceptance.md body: optional `develop: <sha>` header line, then the table rows."""
    rows = []
    for line in text.splitlines():
        if line.strip().startswith("|"):
            row = _parse_row(line)
            if row:
                rows.append(row)
    return rows


def _carried_rows(criteria: list[dict], prev: dict[str, dict], prev_texts: dict[str, str],
                  touched: Callable[[str], bool]) -> tuple[list[dict], set[str]]:
    """PASS rows of the previous report (`prev`, by id) whose text is unchanged and whose feature saw no merge
    touching its task files since (`touched(feature)`). Returns (carried rows, ids the agent must check).
    `prev_texts` are the texts of that run's criteria.md (5-cell reports written before the text cell)."""
    for row_id, old_row in prev.items():
        if not old_row.get("text") and row_id in prev_texts:
            old_row["text"] = prev_texts[row_id]
    carried, check = [], set()
    for row in criteria:
        feature = row["id"].rsplit(".", 1)[0]
        old = prev.get(row["id"])
        if old and old["result"] == "PASS" and " ".join(old.get("text", "").split()) == " ".join(row["text"].split()):
            if not touched(feature):
                carried.append({**old, "text": row["text"]})
                continue
        check.add(row["id"])
    return carried, check


def _render_report(sha: str, rows: list[dict]) -> str:
    # The 6th cell stores the criterion text the row was checked under, so a re-run carries a PASS
    # over only when the text is unchanged (see _carried_rows).
    lines = [f"develop: {sha}", "", "| id | result | evidence | expected vs seen | files | text |",
             "|---|---|---|---|---|---|"]
    for row in rows:
        ev = row.get("evidence", "")
        if row.get("accepted"):
            ev = f"accepted: {row['accepted']}"
        cells = [row["id"], row["result"], ev, row.get("expected_vs_seen", ""), row.get("files", ""),
                 row.get("text", "")]
        # Newlines become spaces: a raw newline would break the row across lines and the parsed
        # text would be only its first line (whitespace-normalised on compare in _carried_rows).
        lines.append("| " + " | ".join(str(c).replace("\n", " ").replace("|", "\\|") for c in cells) + " |")
    return "\n".join(lines) + "\n"


def _criterion_texts(text: str) -> dict[str, str]:
    """id -> criterion text of a criteria.md body."""
    texts = {}
    for line in text.splitlines():
        m = re.match(r"^-\s+(\S+):\s+(.*?)(?:\s+\(from .*\))?$", line.strip())
        if m:
            texts[m.group(1)] = m.group(2)
    return texts


def _criterion_sources(text: str) -> dict[str, str]:
    """id -> source of a criteria.md body; a line without ` (from <source>)` is left out."""
    sources = {}
    for line in text.splitlines():
        m = re.match(r"^-\s+(\S+):\s+.*\(from (.*)\)\s*$", line.strip())
        if m:
            sources[m.group(1)] = m.group(2)
    return sources


def _with_texts(rows: list[dict], texts: dict[str, str]) -> list[dict]:
    return [{**row, "text": texts.get(row["id"], row.get("text", ""))} for row in rows]
