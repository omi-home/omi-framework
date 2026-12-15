import sqlite3
from pathlib import Path

from ..coordination.adapters.sqlite_coordination import SqliteCoordination
from ..coordination.ports import Ports as CoordinationPorts
from ..coordination.use_cases.locks import unlock
from ..items.adapters.sqlite_items import SqliteItems
from ..items.adapters.template_files import TemplateFiles
from ..items.ports import Ports
from ..milestones.adapters.sqlite_milestones import SqliteMilestones
from ..milestones.ports import Ports as MilestonesPorts


def coordination_ports(conn: sqlite3.Connection, root: Path | None = None) -> CoordinationPorts:
    return CoordinationPorts(coordination=SqliteCoordination(conn), items=SqliteItems(conn))


def milestones_ports(conn: sqlite3.Connection, root: Path | None = None) -> MilestonesPorts:
    return MilestonesPorts(milestones=SqliteMilestones(conn))


class _CoordinationLocks:
    def __init__(self, conn):
        self.conn = conn

    def unlock(self, key, actor):
        return unlock(coordination_ports(self.conn), key, actor)


def items_ports(conn: sqlite3.Connection, root: Path | None = None) -> Ports:
    return Ports(items=SqliteItems(conn), templates=TemplateFiles(), locks=_CoordinationLocks(conn))
