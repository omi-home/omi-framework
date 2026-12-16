"""One item's detail for the web page: full item, history, runs, findings and linked documents."""
from ..ports import Ports


def _item_documents(p: Ports, data) -> list[dict]:
    """The item's and its parent's spec/plan/design links, each with the document's status (None: not synced yet)."""
    links = list(data["links"])
    if data["parent"]:
        links += p.items.item_dict(p.items.get_item(data["parent"]))["links"]
    out, seen = [], set()
    for link in links:
        if link["kind"] not in ("spec", "plan", "design"):
            continue
        path = link["target"].rstrip("/")
        if link["kind"] == "design":   # a design document is its folder docs/design/<feature>, as plan_import links it
            path = "/".join(path.split("/")[:3])
        if path not in seen:
            seen.add(path)
            out.append({"kind": link["kind"], "path": path, "status": p.views.document_status(path)})
    return out


def item_detail(p: Ports, key: str) -> dict:
    data = p.items.item_dict(p.items.get_item(key), full=True)
    data["documents"] = _item_documents(p, data)
    data.update(history=p.items.history(key), runs=p.runs.list_runs(key), totals=p.runs.totals(key),
                findings=p.findings.list_findings(item=key))
    return data
