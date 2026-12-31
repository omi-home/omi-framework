"""The status of the features a quality control run checks: `in_qc` while it runs, then `done` or `in_review` by
each one's own rows. A board that fails is a warning: the status never ends a run."""
from ..domain.criteria import merge_equal
from ..ports import Ports


def _move(p: Ports, key: str, status: str, only_from: tuple[str, ...] | None = None) -> None:
    """Set the status; with `only_from`, only when the board has one of those right now."""
    try:
        if only_from and p.board.show(key)["status"] not in only_from:
            return
        p.board.call("move", key, "--status", status)
    except Exception as exc:
        p.warnings.warn(f"{key}: status not set to {status}: {exc}")


def start(p: Ports, features: list[dict]) -> None:
    for feature in features:
        if feature.get("has_plan") and (feature.get("plan_review") or {}).get("state") != "clean":
            p.warnings.warn(f"{feature['key']}: no clean plan review since its last task or bug")
        _move(p, feature["key"], "in_qc")


def settle(p: Ports, criteria: list[dict], rows: list[dict]) -> None:
    """`criteria` are those of every feature, before `merge_equal`: a merged criterion's row counts for each feature
    it stands for. A feature that got an open child meanwhile is `in_progress` and stays so."""
    passed = {row["id"] for row in rows if row["result"] == "PASS" or row.get("accepted")}
    done: dict[str, bool] = {}
    for crit in merge_equal(criteria):
        for feature in crit["features"]:
            done[feature] = done.get(feature, True) and crit["id"] in passed
    for feature, ok in done.items():
        _move(p, feature, "done" if ok else "in_review", only_from=("in_qc", "in_review"))
