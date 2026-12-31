"""Reading the record of deleted items."""


def get_deleted(p, key: str):
    return p.deleted.get(key)


def list_deleted(p) -> list:
    return p.deleted.list()
