from ...shared.domain.errors import BoardError
from ..ports import Ports
from . import set_fields


def check_tree(p: Ports, key: str, reason: str, children: bool) -> list[str]:
    p.items.get_item(key)
    if not (reason and str(reason).strip()):
        raise BoardError(f"{key}: cancelled needs a reason (--reason <text>)")
    rows = p.items.readiness_rows()
    by_key = {r["key"]: r for r in rows}
    kids = {}
    for r in rows:
        kids.setdefault(r["parent"], []).append(r["key"])
    depth = {key: 0}
    queue = [key]
    for k in queue:
        for child in kids.get(k, []):
            if child not in depth:
                depth[child] = depth[k] + 1
                queue.append(child)
    open_desc = sorted((k for k in depth if k != key and by_key[k]["status"] not in ("done", "cancelled")),
                       key=lambda k: by_key[k]["number"])
    if not children and open_desc:
        raise BoardError(f"{key} has open children: {', '.join(open_desc)}; add --children to cancel them too")
    targets = set(open_desc) | {key} if children else {key}
    ids = {k: p.items.get_item(k)["id"] for k in targets}
    deps = {k: {p.items.key_of(d) for d in p.items.dependencies(ids[k])} & targets for k in targets}
    dependents = {k: set() for k in targets}
    for k, ds in deps.items():
        for d in ds:
            dependents[d].add(k)
    ordered = []
    remaining = set(targets)
    while remaining:
        done = set(ordered)
        ready = [k for k in remaining if dependents[k] <= done]
        pick = max(ready or remaining, key=lambda k: (depth[k], -p.items.get_item(k)["number"]))
        ordered.append(pick)
        remaining.remove(pick)
    errors = []
    for k in ordered:
        item = p.items.get_item(k)
        if item["stage"] in set_fields._ACTIVE_STAGES and item["status"] != "blocked":
            errors.append(f"{k}: cannot cancel while the squad works on it (stage {item['stage']}); wait for it to stop")
        elif p.items.queue_state(ids[k]) == "merging":
            errors.append(f"{k}: cannot cancel while it is merging")
        else:
            ext = [d for d in p.items.dependent_open_keys(ids[k]) if d not in targets]
            if ext:
                errors.append(f"{k}: cannot cancel, {', '.join(ext)} depend on it; remove the dependency in the plan first")
    if errors:
        raise BoardError("\n".join(errors))
    return ordered


def cancel_tree(p: Ports, key: str, reason: str, children: bool, actor: str) -> list[str]:
    ordered = check_tree(p, key, reason, children)
    for k in ordered:
        set_fields.set_fields(p, k, actor, reason=reason, status="cancelled")
    return ordered
