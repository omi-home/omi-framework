import sqlite3
from pathlib import Path

from ..coordination.adapters.sqlite_coordination import SqliteCoordination
from ..coordination.ports import Ports as CoordinationPorts
from ..coordination.use_cases.locks import unlock
from ..findings.adapters.sqlite_findings import SqliteFindings
from ..findings.ports import Ports as FindingsPorts
from ..items.adapters.sqlite_items import SqliteItems
from ..items.adapters.template_files import TemplateFiles
from ..items.ports import Ports
from ..items.use_cases.show_item import get_item as show_get_item
from ..milestones.adapters.sqlite_milestones import SqliteMilestones
from ..milestones.ports import Ports as MilestonesPorts
from ..runs.adapters.sqlite_runs import SqliteRuns
from ..runs.ports import Ports as RunsPorts


class _ItemsBridge:
    def __init__(self, conn):
        self.conn = conn

    def get_item(self, key):
        return show_get_item(items_ports(self.conn), key)

    def log_event(self, item_id, actor, field, old, new):
        items_ports(self.conn).items.log_event(item_id, actor, field, old, new)


def coordination_ports(conn: sqlite3.Connection, root: Path | None = None) -> CoordinationPorts:
    return CoordinationPorts(coordination=SqliteCoordination(conn), items=_ItemsBridge(conn))


def findings_ports(conn: sqlite3.Connection, root: Path | None = None) -> FindingsPorts:
    return FindingsPorts(findings=SqliteFindings(conn), items=_ItemsBridge(conn))


def milestones_ports(conn: sqlite3.Connection, root: Path | None = None) -> MilestonesPorts:
    return MilestonesPorts(milestones=SqliteMilestones(conn))


def runs_ports(conn: sqlite3.Connection, root: Path | None = None) -> RunsPorts:
    return RunsPorts(runs=SqliteRuns(conn), items=_ItemsBridge(conn))


class _CoordinationLocks:
    def __init__(self, conn):
        self.conn = conn

    def unlock(self, key, actor):
        return unlock(coordination_ports(self.conn), key, actor)


def items_ports(conn: sqlite3.Connection, root: Path | None = None) -> Ports:
    return Ports(items=SqliteItems(conn), templates=TemplateFiles(), locks=_CoordinationLocks(conn))
