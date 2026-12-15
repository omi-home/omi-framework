import sqlite3
from pathlib import Path

from ..items.adapters.sqlite_items import SqliteItems
from ..items.adapters.template_files import TemplateFiles
from ..items.ports import Locks, Ports


class _CoordinationLocks:
    def __init__(self, conn):
        self.conn = conn

    def unlock(self, key, actor):
        from .. import coordination
        return coordination.unlock(self.conn, key, actor)


def items_ports(conn: sqlite3.Connection, root: Path | None = None) -> Ports:
    return Ports(items=SqliteItems(conn), templates=TemplateFiles(root), locks=_CoordinationLocks(conn))
