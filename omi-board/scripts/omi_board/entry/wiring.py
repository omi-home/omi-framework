import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from ..accounts.adapters.dpapi_secret_box import DpapiSecretBox
from ..accounts.adapters.sqlite_accounts import SqliteAccounts
from ..accounts.ports import Ports as AccountsPorts
from ..accounts.use_cases.add_account import add_account as add_account_case
from ..accounts.use_cases.rest_account import rest_account as rest_account_case
from ..accounts.use_cases.secret_of import secret_of as secret_of_case
from ..coordination.adapters.sqlite_coordination import SqliteCoordination
from ..coordination.ports import Ports as CoordinationPorts
from ..coordination.use_cases.live_signs import live_signs as live_signs_case
from ..coordination.use_cases.locks import lock, locks as locks_case, unlock
from ..coordination.use_cases.queue import queue_list as queue_list_case
from ..documents.adapters.doc_files import DocFiles
from ..documents.adapters.sqlite_documents import SqliteDocuments
from ..documents.adapters.sqlite_plan_reviews import SqlitePlanReviews
from ..documents.ports import Ports as DocumentsPorts
from ..documents.use_cases.show_docs import list_docs as list_docs_case
from ..documents.use_cases.sync import sync as sync_documents
from ..field_feedback.adapters.sqlite_reports import SqliteReports
from ..field_feedback.ports import Ports as FieldFeedbackPorts
from ..field_feedback.use_cases.handle_report import list_reports as list_reports_case
from ..findings.adapters.sqlite_findings import SqliteFindings
from ..findings.ports import Ports as FindingsPorts
from ..findings.use_cases import lifecycle
from ..findings.use_cases.list_findings import list_findings as list_findings_case
from ..items.adapters.sqlite_deleted_items import SqliteDeletedItems
from ..items.adapters.sqlite_items import SqliteItems
from ..items.adapters.template_files import TemplateFiles
from ..items.domain.catalog import TASK_KINDS
from ..items.ports import Ports
from ..items.use_cases import add_item, close_parent, dependencies, labels, links, set_fields, set_files
from ..items.use_cases.history import history as history_case
from ..items.use_cases.list_items import list_items as list_items_case
from ..items.use_cases.show_item import get_item as show_get_item, item_dict as item_dict_case, waits_for as show_waits_for
from ..milestones.adapters.sqlite_milestones import SqliteMilestones
from ..milestones.ports import Ports as MilestonesPorts
from ..milestones.use_cases.list_milestones import list_milestones as list_milestones_case
from ..plans.adapters.repo_files import RepoFiles
from ..plans.adapters.sqlite_plans import SqlitePlans
from ..plans.ports import Ports as PlansPorts
from ..profiles.adapters.sqlite_profiles import SqliteProfiles
from ..profiles.ports import Ports as ProfilesPorts
from ..profiles.use_cases.add_profile import add_profile as add_profile_case
from ..profiles.use_cases.check_profile import check_profiles as check_profiles_case
from ..profiles.use_cases.edit_profile import edit_profile as edit_profile_case
from ..runs.adapters.sqlite_runs import SqliteRuns
from ..runs.ports import Ports as RunsPorts
from ..runs.use_cases.list_runs import list_runs as list_runs_case, totals as totals_case
from ..settings.adapters.setting_file import SettingFile
from ..settings.adapters.sqlite_settings import SqliteSettings
from ..settings.ports import Ports as SettingsPorts
from ..plans.use_cases.files_check import check as files_check_case
from ..shared.adapters.sqlite.connection import board_file
from ..shared.domain.errors import BoardError
from ..shared.domain.quota_sources import QUOTA_SOURCES
from ..views.adapters.sqlite_views import SqliteViews
from ..views.ports import Ports as ViewsPorts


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


class _DocumentsSyncer:
    def __init__(self, get_ports):
        self.get_ports = get_ports

    def sync(self, paths=None, actor="main"):
        return sync_documents(self.get_ports(), paths, actor)


def _root_of(conn) -> Path | None:
    """Workspace root from the board file `<root>/.omi/board/board.db` (None for an in-memory board)."""
    file = board_file(conn)
    return Path(file).parents[2] if file else None


class _DocumentsItems:
    def __init__(self, conn):
        self.conn = conn

    def closed_tasks(self, plan_path):
        return SqlitePlans(self.conn).closed_tasks(plan_path)


class _DocumentsPlans:
    def __init__(self, conn, root):
        self.conn, self.root = conn, root

    def files_check(self, plan, repo):
        base = self.root if self.root is not None else _root_of(self.conn)
        return files_check_case(plans_ports(self.conn, base, base / repo if base is not None else None), plan)


def documents_ports(conn: sqlite3.Connection, root: Path | None = None) -> DocumentsPorts:
    docs = SqliteDocuments(conn)
    files = DocFiles(root if root is not None else _root_of(conn))
    ports = DocumentsPorts(docs, files, syncer=_DocumentsSyncer(lambda: ports),
                           items=_DocumentsItems(conn), plans=_DocumentsPlans(conn, root),
                           reviews=SqlitePlanReviews(conn))
    return ports


def runs_ports(conn: sqlite3.Connection, root: Path | None = None) -> RunsPorts:
    return RunsPorts(runs=SqliteRuns(conn), items=_ItemsBridge(conn))


class _CoordinationLocks:
    def __init__(self, conn):
        self.conn = conn

    def lock(self, key, actor):
        return lock(coordination_ports(self.conn), key, actor)

    def unlock(self, key, actor):
        return unlock(coordination_ports(self.conn), key, actor)


class _ItemsFindings:
    def __init__(self, conn):
        self.conn = conn

    def release(self, key, actor):
        return lifecycle.release(findings_ports(self.conn), item=key, actor=actor)


def items_ports(conn: sqlite3.Connection, root: Path | None = None) -> Ports:
    return Ports(items=SqliteItems(conn), templates=TemplateFiles(), locks=_CoordinationLocks(conn),
                 deleted=SqliteDeletedItems(conn), findings=_ItemsFindings(conn))


class _PlansItems:
    """The items use cases a plan import calls, each with the items Ports of the same connection."""

    def __init__(self, conn):
        self.conn = conn

    def add_item(self, prefix, kind, title, *, body, risk, level, repo, parent, actor):
        return add_item.add_item(items_ports(self.conn), prefix, kind, title, body=body, risk=risk, level=level,
                                 repo=repo, parent=parent, actor=actor)

    def get_item(self, key):
        return show_get_item(items_ports(self.conn), key)

    def set_fields(self, key, actor, **fields):
        return set_fields.set_fields(items_ports(self.conn), key, actor, **fields)

    def set_files(self, key, files, actor, run_only=()):
        return set_files.set_files(items_ports(self.conn), key, files, actor, run_only)

    def add_label(self, key, label, actor):
        return labels.add_label(items_ports(self.conn), key, label, actor)

    def remove_label(self, key, label, actor):
        return labels.remove_label(items_ports(self.conn), key, label, actor)

    def add_link(self, key, kind, target, actor):
        return links.add_link(items_ports(self.conn), key, kind, target, actor)

    def remove_link(self, key, kind, target, actor):
        return links.remove_link(items_ports(self.conn), key, kind, target, actor)

    def add_dependency(self, key, on_key, actor):
        return dependencies.add_dependency(items_ports(self.conn), key, on_key, actor)

    def remove_dependency(self, key, on_key, actor):
        return dependencies.remove_dependency(items_ports(self.conn), key, on_key, actor)

    def log_event(self, item_id, actor, field, old, new):
        items_ports(self.conn).items.log_event(item_id, actor, field, old, new)


class _AdoptItems(SqliteItems):
    def sync_feature(self, parent_id):
        row = self.get_item(self.key_of(parent_id))
        only = parent_id if row["kind"] not in TASK_KINDS and not self.child_statuses(parent_id) else None
        closed = SimpleNamespace(
            get_item=self.get_item, key_of=self.key_of,
            child_statuses=lambda pid: ["done"] if pid == only else self.child_statuses(pid),
            log_event=self.log_event, update_item=self.update_item)
        close_parent.sync_feature(SimpleNamespace(items=closed, findings=_ItemsFindings(self.conn)), parent_id)


def field_feedback_ports(conn: sqlite3.Connection) -> FieldFeedbackPorts:
    return FieldFeedbackPorts(reports=SqliteReports(conn), items=_AdoptItems(conn))


class _MilestoneNames:
    def __init__(self, conn):
        self.conn = conn

    def exists(self, name):
        return milestones_ports(self.conn).milestones.exists(name)


def plans_ports(conn: sqlite3.Connection, root: Path | None = None, repo_dir: Path | None = None) -> PlansPorts:
    """`repo_dir` is the repo files-check reads; files-check runs with no board (conn None)."""
    root = root if root is not None else _root_of(conn)
    return PlansPorts(plans=SqlitePlans(conn), files=RepoFiles(root, repo_dir), items=_PlansItems(conn),
                      milestones=_MilestoneNames(conn),
                      documents=_DocumentsSyncer(lambda: documents_ports(conn, root)),
                      feedback=field_feedback_ports(conn).reports)


def _read_cost(source: str | None):
    """The registry's read cost of a quota source (None: no source); the quota modules are not loaded."""
    info = QUOTA_SOURCES.get(source) if source is not None else None
    return None if info is None else info["read_cost"]


class _LazyCatalog:
    """The model catalog port; the HTTP adapter loads on the first fetch, so account writes never import it."""

    def __init__(self, opener):
        self.opener = opener

    def fetch(self, account, secret):
        from ..accounts.adapters.model_catalog_http import ModelCatalogHttp
        return ModelCatalogHttp(self.opener).fetch(account, secret)


def accounts_ports(conn: sqlite3.Connection, root: Path | None = None, opener=None) -> AccountsPorts:
    """`opener` is the HTTP opener of the model-catalog fetches (default urllib with redirects refused)."""
    return AccountsPorts(accounts=SqliteAccounts(conn, _read_cost), secret_box=DpapiSecretBox(),
                         catalog=_LazyCatalog(opener), profiles=_SquadProfiles(conn),
                         runs=SqliteRuns(conn))


class _SquadProfiles:
    """The profile check the accounts writes run before returning."""

    def __init__(self, conn):
        self.conn = conn

    def check_profiles(self) -> None:
        check_profiles_case(profiles_ports(self.conn))


class _Accounts:
    """The accounts use cases quota calls."""

    def __init__(self, conn):
        self.conn = conn

    def account(self, name):
        return accounts_ports(self.conn).accounts.account(name)

    def secret_of(self, name):
        return secret_of_case(accounts_ports(self.conn), name)

    def rest_account(self, name, until, error, actor):
        rest_account_case(accounts_ports(self.conn), name, until, error, actor)

    def settings(self):
        return settings_ports(self.conn).settings.settings_values()


def quota_ports(conn: sqlite3.Connection, root: Path | None = None, opener=None):
    """`opener` is the HTTP opener of the quota reads (default urllib.request.urlopen, looked up per read)."""
    from ..quota.adapters.readers import Readers
    from ..quota.adapters.sqlite_quota import SqliteQuota
    from ..quota.ports import Ports as QuotaPorts
    quota = SqliteQuota(conn)
    return QuotaPorts(quota=quota, accounts=_Accounts(conn), readers=Readers(quota, opener))


class _ProfileAccounts:
    """The accounts the profile checks and a pick read, through the accounts use cases/repo."""

    def __init__(self, conn):
        self.conn = conn

    def account(self, name):
        return accounts_ports(self.conn).accounts.account(name)

    def subscription_accounts(self):
        return accounts_ports(self.conn).accounts.subscription_accounts()

    def providers(self):
        """The providers with a quota read: a subscription source's id is its provider's."""
        return tuple(s for s, info in QUOTA_SOURCES.items() if info["kind"] == "subscription")

    def models_for(self, account_id):
        return accounts_ports(self.conn).accounts.models(account_id)


class _ProfileSettings:
    def __init__(self, conn):
        self.conn = conn

    def settings_values(self):
        return settings_ports(self.conn).settings.settings_values()


class _ProfileRuns:
    def __init__(self, conn):
        self.conn = conn

    def running_counts(self):
        return SqliteRuns(self.conn).running_counts()

    def last_run_by_account(self):
        return SqliteRuns(self.conn).last_run_by_account()


def profiles_ports(conn: sqlite3.Connection, root: Path | None = None) -> ProfilesPorts:
    return ProfilesPorts(profiles=SqliteProfiles(conn), accounts=_ProfileAccounts(conn),
                         settings=_ProfileSettings(conn), runs=_ProfileRuns(conn))


class _SettingsAccounts:
    """The default subscription an import creates (its secret comes from the environment)."""

    def __init__(self, conn):
        self.conn = conn

    def add_default_account(self, actor, models):
        return add_account_case(accounts_ports(self.conn), "default", "subscription", actor,
                                secret=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"), models=models)

    def has_accounts(self):
        return accounts_ports(self.conn).accounts.has_accounts()

    def accounts_in_show(self, now):
        from ..quota.use_cases.current import current as quota_current_case
        conn = self.conn
        accounts = accounts_ports(conn).accounts
        return [{**accounts.account_dict(r), "usage": quota_current_case(quota_ports(conn), r["name"], now)}
                for r in accounts.all_accounts()]


class _SettingsProfiles:
    """The profile use cases settings calls, each with the profiles Ports of the same connection."""

    def __init__(self, conn):
        self.conn = conn

    def all_profiles(self):
        return profiles_ports(self.conn).profiles.all_profiles()

    def add_profile(self, name, role, model, effort, actor, harness="claudecode", account=None, level="medium"):
        return add_profile_case(profiles_ports(self.conn), name, role, model, effort, actor, harness=harness,
                                account=account, level=level)

    def edit_profile(self, name, actor, **fields):
        return edit_profile_case(profiles_ports(self.conn), name, actor, **fields)


def settings_ports(conn: sqlite3.Connection, root: Path | None = None) -> SettingsPorts:
    return SettingsPorts(settings=SqliteSettings(conn),
                         setting_file=SettingFile(root if root is not None else _root_of(conn)),
                         accounts=_SettingsAccounts(conn), profiles=_SettingsProfiles(conn))


class _ViewsItems:
    """The items use cases the views read, each with the items Ports of the same connection."""

    def __init__(self, conn):
        self.conn = conn

    def list_items(self, **filters):
        return list_items_case(items_ports(self.conn), **filters)

    def item_dict(self, row, full=False, waits=None):
        return item_dict_case(items_ports(self.conn), row, full, waits)

    def waits_for(self):
        return show_waits_for(items_ports(self.conn))

    def get_item(self, key):
        return show_get_item(items_ports(self.conn), key)

    def history(self, key):
        return history_case(items_ports(self.conn), key)


class _ViewsRuns:
    """The runs use cases the views read."""

    def __init__(self, conn):
        self.conn = conn

    def list_runs(self, key):
        return list_runs_case(runs_ports(self.conn), key)

    def totals(self, key):
        return totals_case(runs_ports(self.conn), key)


class _ViewsFindings:
    def __init__(self, conn):
        self.conn = conn

    def list_findings(self, *, status=None, repo=None, file=None, item=None):
        return list_findings_case(findings_ports(self.conn), status=status, repo=repo, file=file, item=item)


class _ViewsCoordination:
    def __init__(self, conn):
        self.conn = conn

    def locks(self):
        return locks_case(coordination_ports(self.conn))

    def queue_list(self):
        return queue_list_case(coordination_ports(self.conn))

    def live_signs(self):
        return live_signs_case(coordination_ports(self.conn))


class _ViewsDocuments:
    def __init__(self, conn, root=None):
        self.conn = conn
        self.root = root

    def list_docs(self, kind=None, status=None):
        return list_docs_case(documents_ports(self.conn, self.root), kind, status)


class _ViewsMilestones:
    def __init__(self, conn):
        self.conn = conn

    def list_milestones(self):
        return list_milestones_case(milestones_ports(self.conn))


class _ViewsFeedback:
    def __init__(self, conn):
        self.conn = conn

    def list_reports(self, *, status=None, plugin=None):
        return list_reports_case(field_feedback_ports(self.conn), status=status, plugin=plugin)


def views_ports(conn: sqlite3.Connection, root: Path | None = None) -> ViewsPorts:
    """The web's reads."""
    return ViewsPorts(views=SqliteViews(conn), items=_ViewsItems(conn), runs=_ViewsRuns(conn),
                      findings=_ViewsFindings(conn), feedback=_ViewsFeedback(conn),
                      coordination=_ViewsCoordination(conn),
                      documents=_ViewsDocuments(conn, root), milestones=_ViewsMilestones(conn))
