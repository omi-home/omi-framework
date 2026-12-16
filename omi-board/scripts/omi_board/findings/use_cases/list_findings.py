from ..ports import Ports


def list_findings(p: Ports, *, status=None, repo=None, file=None, item=None) -> list[dict]:
    item_id = p.items.get_item(item)["id"] if item is not None else None
    return [p.findings.finding_dict(r) for r in p.findings.filtered(status, repo, file, item_id)]


def show(p: Ports, key: str) -> dict:
    return p.findings.finding_dict(p.findings.require(key))
