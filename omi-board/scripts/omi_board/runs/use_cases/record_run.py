"""Record a run: add it, start it, finish it; price it from its account when no cost was reported."""
from ...shared.domain.errors import BoardError
from ..domain.run_fields import COLUMNS, price
from ..ports import Ports


def _check(fields):
    unknown = set(fields) - set(COLUMNS)
    if unknown:
        raise ValueError(f"unknown agent_runs fields: {sorted(unknown)}")


def _price(p: Ports, run_id: int) -> None:
    run = p.runs.run(run_id)
    if run["cost_usd"] is not None or run["account"] is None:
        return
    acc = p.runs.account_prices(run["account"])
    cost = price(dict(run), {k: acc[f"price_{k}"] for k in ("input", "output", "cache_read", "cache_write")}) if acc else None
    if cost is not None:
        p.runs.update_run(run_id, cost_usd=cost)


def add_run(p: Ports, key: str, **fields) -> int:
    item = p.items.get_item(key)
    _check(fields)
    run_id = p.runs.insert_run(item["id"], **fields)
    if fields.get("outcome") != "running":   # a started run is priced when it finishes
        _price(p, run_id)
    return run_id


def start_run(p: Ports, key: str, **fields) -> int:
    """Record a run when it starts; finish_run fills in the rest."""
    return add_run(p, key, **{**fields, "outcome": "running"})


def finish_run(p: Ports, key: str, run_id: int, **fields) -> None:
    _check(fields)
    item = p.items.get_item(key)
    if not p.runs.run_of(run_id, item["id"]):
        raise BoardError(f"run {run_id} is not a run of {key}")
    p.runs.update_run(run_id, **fields)
    _price(p, run_id)
