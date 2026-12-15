"""List runs and their totals, for one item or for the whole board."""
import json

from ..domain.run_fields import COLUMNS, TOKEN_COLUMNS
from ..ports import Ports


def list_runs(p: Ports, key: str | None) -> list[dict]:
    item_id = p.items.get_item(key)["id"] if key else None
    return [{"key": r["key"], "at": r["created_at"], "session": r["harness_session"],
             **{c: r[c] for c in COLUMNS if c != "harness_session"},
             "skills": json.loads(r["skills"]) if r["skills"] else None} for r in p.runs.runs_for(item_id)]


def totals(p: Ports, key: str | None) -> dict:
    item_id = p.items.get_item(key)["id"] if key else None
    row = p.runs.totals_row(item_id)
    data = {"runs": row[0], **dict(zip(TOKEN_COLUMNS, row[1:5]))}
    data["cost_usd"] = round(row[5], 6)   # float sums drift (0.05 + 0.02); a millionth of a dollar is enough
    return data
