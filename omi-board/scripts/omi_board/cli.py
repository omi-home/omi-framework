"""omi-board CLI: commands map to feature modules; output is a table or, with --json, JSON on stdout.

Each handler gets (args, conn, root) inside one BEGIN IMMEDIATE transaction and returns (json data, text).
"""
import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from .documents.adapters.doc_files import DocFiles
from .documents.use_cases.approve import approve as approve_doc
from .documents.use_cases.diff import diff as diff_doc
from .documents.use_cases.show_docs import get_doc, list_docs, version_content
from .documents.use_cases.supersede import supersede as supersede_doc
from .documents.use_cases.sync import sync as sync_doc
from .findings.domain.quick_format import parse_quick
from .findings.use_cases.add_finding import add_finding
from .findings.use_cases.lifecycle import dismiss, plan, release, resolve
from .findings.use_cases.list_findings import list_findings, show
from .findings.use_cases.match import match
from . import squad_config as sc
from .accounts.domain.account_rules import KINDS, clean_secret
from .accounts.use_cases import add_account as add_account_case, edit_account as edit_account_case, fetch_models, move_account as move_account_case, remove_account as remove_account_case, rest_account as rest_account_case, secret_of as secret_of_case, set_models as set_models_case
from .coordination.use_cases import locks as locks_case, queue as queue_case
from .entry import wiring
from .milestones.use_cases import add_milestone as add_milestone_case, close_milestone as close_milestone_case, list_milestones as list_milestones_case
from .plans.domain.plan_parser import parse_plan
from .plans.domain.run_steps import line as check_line
from .plans.use_cases.files_check import check as files_check
from .plans.use_cases.import_plan import import_plan
from .quota.use_cases import record as record_case, refresh as refresh_case, threshold_usage as threshold_usage_case
from .runs.domain.run_fields import COLUMNS, skills_json
from .runs.use_cases import list_runs as list_runs_case, record_run
from .items.domain import catalog, sections
from .items.use_cases import add_item as add_item_case, dependencies, history as history_case, labels, links, list_items as list_items_case, set_fields, set_files, show_item, template as template_case
from .shared.adapters.sqlite.backup import backup
from .shared.adapters.sqlite.connection import open_board, transaction
from .shared.adapters.workspace_root import id_prefix
from .shared.domain.errors import BoardError, RootError


def _items(conn, root):
    return wiring.items_ports(conn, root)


def _milestones(conn):
    return wiring.milestones_ports(conn)


def _coordination(conn):
    return wiring.coordination_ports(conn)


def _findings(conn):
    return wiring.findings_ports(conn)


def _documents(conn, root):
    return wiring.documents_ports(conn, root)


def _runs(conn):
    return wiring.runs_ports(conn)


NONE_WORDS = ("none", "")


class _Parser(argparse.ArgumentParser):
    """Usage errors are user errors: exit 1 with one line, like every other bad value. A `--file`
    value is the one exception: argparse type errors on it exit 2 (see _file_arg)."""

    def error(self, message):
        # Only _file_arg's own error (edit --file) is a usage error (exit 2); every other bad
        # value exits 1 -- including `finding add --file` with no value and unrecognized --file.
        if "argument --file: '" in message and "must be <create|modify|test>" in message:
            raise RootError(message)
        raise BoardError(message)


def _nullable(value):
    """`--risk none` clears a nullable field."""
    return None if value is not None and value.lower() in NONE_WORDS else value


def _file_arg(value):
    """`--file modify:a.py` -> ('modify', 'a.py'); `--file none` clears. A malformed value is a usage
    error (exit 2, like argparse), not a bad value (exit 1): no board was opened yet."""
    if value.lower() == "none":
        return ("none", None)
    action, sep, path = value.partition(":")
    if not sep or action not in catalog.FILE_ACTIONS or not path:
        raise argparse.ArgumentTypeError(
            f"'{value}' must be <create|modify|test>:<path> or none (e.g. modify:a.py)")
    return (action, path)


def _port(value):
    """0 (any free port) or a port whose fallback range port..port+9 stays within 65535."""
    from . import web
    port = int(value) if value.isdigit() else -1
    if not 0 <= port <= 65535 - (web.PORT_TRIES - 1):
        raise argparse.ArgumentTypeError(f"'{value}' must be 0-{65535 - (web.PORT_TRIES - 1)}")
    return port


def _table(rows: list[dict]) -> str:
    if not rows:
        return "(no items)"
    cols = ("key", "status", "stage", "level", "kind", "title")
    shown = {"title": lambda r: catalog.tagged(r["kind"], r["title"]), "level": lambda r: r["effective_level"]}
    cells = [[str((shown[c](r) if c in shown else r[c]) or "-") for c in cols] for r in rows]
    widths = [max(len(c.upper()), *(len(row[i]) for row in cells)) for i, c in enumerate(cols)]
    lines = ["  ".join(c.upper().ljust(w) for c, w in zip(cols, widths)).rstrip()]
    lines += ["  ".join(v.ljust(w) for v, w in zip(row, widths)).rstrip() for row in cells]
    return "\n".join(lines)


def _show_text(data: dict) -> str:
    return "\n".join(f"{name}: {json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value}"
                     for name, value in data.items())


# ---- handlers ---------------------------------------------------------------------------------------------

def _cmd_backup(args, conn, root):
    path = backup(root)
    return {"path": path.as_posix()}, path.as_posix()


def _read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise BoardError(f"cannot read {path}: {exc.strerror}") from None


def _cmd_add(args, conn, root):
    p = _items(conn, root)
    body = _read_text(args.body_file) if args.body_file is not None else args.body
    if body is None:
        body = template_case.template(p, args.kind)
    elif missing := sections.missing_sections(template_case.template(p, args.kind), body):
        raise BoardError(f"{args.kind} body is missing section {', '.join(missing)}; see `template {args.kind}` for the sections")
    key = add_item_case.add_item(p, id_prefix(root), args.kind, args.title, body=body, priority=args.priority, risk=args.risk, level=args.level, repo=args.repo, parent=args.parent, actor=args.actor)
    return {"key": key}, key


def _cmd_show(args, conn, root):
    p = _items(conn, root)
    data = show_item.item_dict(p, show_item.get_item(p, args.key), full=True)
    return data, _show_text({**data, "title": catalog.tagged(data["kind"], data["title"])})


def _cmd_template(args, conn, root):
    text = template_case.template(_items(conn, root), args.kind)
    return {"kind": args.kind, "template": text}, text.rstrip("\n")


def _cmd_list(args, conn, root):
    p = _items(conn, root)
    rows = list_items_case.list_items(p, status=args.status, stage=args.stage, kind=args.kind, assignee=args.assignee, milestone=args.milestone, label=args.label, repo=args.repo)
    data = [show_item.item_dict(p, r) for r in rows]
    return data, _table(data)



def _cmd_edit(args, conn, root):
    fields = {name: getattr(args, name) for name in ("title", "body", "priority", "estimate")
              if getattr(args, name) is not None}
    fields.update({name: _nullable(getattr(args, name)) for name in ("risk", "level", "repo", "parent", "milestone")
                   if getattr(args, name) is not None})
    changed = set_fields.set_fields(_items(conn, root), args.key, args.actor, **fields)
    given = getattr(args, "file", None)
    if given is not None:
        files = [] if any(action == "none" for action, _ in given) else list(given)
        if set_files.set_files(_items(conn, root), args.key, files, args.actor):
            changed.append("files")
    return _changed(args.key, changed)


def _cmd_move(args, conn, root):
    fields = {"status": args.status} if args.status is not None else {"stage": args.stage}
    return _changed(args.key, set_fields.set_fields(_items(conn, root), args.key, args.actor, reason=args.reason, **fields))


def _cmd_assign(args, conn, root):
    return _changed(args.key, set_fields.set_fields(_items(conn, root), args.key, args.actor, assignee=_nullable(args.who)))


def _cmd_history(args, conn, root):
    data = history_case.history(_items(conn, root), args.key)
    text = "\n".join(f"{e['at']}  {e['actor']}  {e['field']}: {e['old']} -> {e['new']}" for e in data)
    return data, text


def _changed(key, changed):
    return {"key": key, "changed": changed}, f"{key}: {', '.join(changed) or 'no change'}"


def _cmd_label(args, conn, root):
    if args.remove:
        done = labels.remove_label(_items(conn, root), args.key, args.label, args.actor)
    else:
        done = labels.add_label(_items(conn, root), args.key, args.label, args.actor)
    return _changed(args.key, ["label"] if done else [])


def _cmd_link(args, conn, root):
    return _changed(args.key, ["link"] if links.add_link(_items(conn, root), args.key, args.kind, args.target, args.actor) else [])


def _cmd_depend(args, conn, root):
    if args.remove:
        done = dependencies.remove_dependency(_items(conn, root), args.key, args.on_key, args.actor)
    else:
        done = dependencies.add_dependency(_items(conn, root), args.key, args.on_key, args.actor)
    return _changed(args.key, ["depends_on"] if done else [])


def _milestone_text(m):
    return f"{m['name']}  {m['state']}  due {m['due_date'] or '-'}  open {m['open_items']}  done {m['done_items']}"


def _cmd_milestone(args, conn, root):
    if args.action != "list" and not args.name:
        raise BoardError(f"milestone {args.action} needs a name")
    if args.action == "add":
        data = add_milestone_case.add_milestone(_milestones(conn), args.name, args.due)
    elif args.action == "close":
        data = close_milestone_case.close_milestone(_milestones(conn), args.name)
    else:
        data = list_milestones_case.list_milestones(_milestones(conn))
        return data, "\n".join(_milestone_text(m) for m in data) or "(no milestones)"
    return data, _milestone_text(data)


def _cmd_import_plan(args, conn, root):
    if conn.execute("SELECT 1 FROM items LIMIT 1").fetchone():
        backup(root)   # snapshot of the committed board, taken before this transaction writes
    plan = Path(args.plan)   # relative to the workspace, as the board skill writes it, not to the shell's cwd
    data = import_plan(wiring.plans_ports(conn, root), plan if plan.is_absolute() else root / plan, repo=args.repo,
                       actor=args.actor)
    text = (f"feature {data['feature']}; created {', '.join(data['created']) or '-'}; "
            f"updated {', '.join(data['updated']) or '-'}")
    if data["missing"]:
        text += f"; in the board but not in the plan: Task {', Task '.join(map(str, data['missing']))}"
    repo, tasks = data.pop("repo"), data.pop("tasks")
    data["warnings"] = [check_line(f) for f in files_check(wiring.plans_ports(conn, root, root / repo), {"tasks": tasks})]
    for warning in data["warnings"]:
        text += f"\nwarning: {warning}"
    return data, text


def _cmd_files_check(args, conn, root):
    plan = Path(args.plan)
    ports = wiring.plans_ports(conn, root, root / args.repo)
    found = files_check(ports, parse_plan(ports.files.read_plan(plan if plan.is_absolute() else root / plan), args.plan))
    return {"missing": found}, "\n".join(check_line(f) for f in found) or "(no missing tests)"


def _cmd_lock(args, conn, root):
    paths = locks_case.lock(_coordination(conn), args.key, args.actor)
    return {"key": args.key, "paths": paths}, f"{args.key} holds {', '.join(paths) or 'no files'}"


def _cmd_unlock(args, conn, root):
    paths = locks_case.unlock(_coordination(conn), args.key, args.actor)
    return {"key": args.key, "paths": paths}, f"{args.key} released {', '.join(paths) or 'nothing'}"


def _cmd_locks(args, conn, root):
    data = locks_case.locks(_coordination(conn))
    return data, "\n".join(f"{l['repo'] or '.'}/{l['path']}  {l['key']}" for l in data) or "(no locks)"


def _cmd_queue(args, conn, root):
    if args.action == "list":
        data = queue_case.queue_list(_coordination(conn))
        return data, "\n".join(f"{q['position']}. {q['key']}  {q['state']}" for q in data) or "(queue empty)"
    if args.action == "next":
        key = queue_case.queue_next(_coordination(conn), args.actor)
        if key is None:
            raise BoardError("merge queue empty or busy")
        return {"key": key}, key
    if not args.key:
        raise BoardError(f"queue {args.action} needs an item key")
    {"add": queue_case.queue_add, "requeue": queue_case.queue_requeue,
     "done": queue_case.queue_done}[args.action](_coordination(conn), args.key, args.actor)
    return {"key": args.key}, f"{args.key}: queue {args.action}"


def _cmd_agent_run(args, conn, root):
    if args.action in ("add", "start"):
        if not args.key:
            raise BoardError(f"agent-run {args.action} needs an item key")
        fields = {column: getattr(args, column) for column in COLUMNS
                  if column not in ("harness_session", "cost_usd", "skills") and getattr(args, column) is not None}
        fields.update({c: v for c, v in (("harness_session", args.session), ("cost_usd", args.cost)) if v is not None})
        if args.skills is not None:
            fields["skills"] = skills_json(args.skills)
        if args.action == "start":
            run_id = record_run.start_run(_runs(conn), args.key, **fields)
            return {"key": args.key, "run": run_id}, f"{args.key}: run {run_id} started"
        if args.run_id is not None:
            record_run.finish_run(_runs(conn), args.key, args.run_id, **fields)
            return {"key": args.key, "run": args.run_id}, f"{args.key}: run {args.run_id} updated"
        run_id = record_run.add_run(_runs(conn), args.key, **fields)
        return {"key": args.key, "run": run_id}, f"{args.key}: run {run_id} recorded"
    data = {"runs": list_runs_case.list_runs(_runs(conn), args.key), "totals": list_runs_case.totals(_runs(conn), args.key)}
    t = data["totals"]
    text = (f"{t['runs']} runs, input {t['input_tokens']}, output {t['output_tokens']}, "
            f"cache read {t['cache_read_tokens']}, cache creation {t['cache_creation_tokens']}, ${t['cost_usd']}")
    return data, text


def _finding_line(f):
    lines = f"L{f['line_start']}" + (f"-{f['line_end']}" if f["line_end"] else "")
    return f"{f['key']}  {f['status']}  {f['severity']}  {f['repo'] or '.'}/{f['file']}:{lines}  {f['text']}"


def _findings_out(data):
    return data, "\n".join(_finding_line(f) for f in data) or "(no findings)"


def _keys_out(keys):
    return {"keys": keys}, ", ".join(keys) or "(none)"


def _cmd_finding_add(args, conn, root):
    if args.source:
        try:
            text = Path(args.source).read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise BoardError(f"cannot read {args.source}: {exc.strerror}") from None
        parsed = parse_quick(text, args.file)
        if not parsed:
            raise BoardError(f"{args.source}: no '<file>:L<n>: <severity>: <text>' lines")
    else:
        missing = [flag for flag in ("file", "line", "severity", "text") if not getattr(args, flag)]
        if missing:
            raise BoardError(f"finding add needs --from, or --{', --'.join(missing)}")
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", args.line)
        if not m:
            raise BoardError(f"--line '{args.line}' must be N or N-M")
        parsed = [{"file": args.file, "line_start": int(m.group(1)), "line_end": int(m.group(2)) if m.group(2) else None,
                   "severity": args.severity, "text": args.text}]
    return _keys_out([add_finding(_findings(conn), item=args.item, repo=args.repo, actor=args.actor, **f) for f in parsed])


def _cmd_finding_list(args, conn, root):
    return _findings_out(list_findings(_findings(conn), status=args.status, repo=args.repo, file=args.file, item=args.item))


def _cmd_finding_show(args, conn, root):
    data = show(_findings(conn), args.key)
    return data, _show_text(data)


def _cmd_finding_match(args, conn, root):
    return _findings_out(match(_findings(conn), args.key))


def _cmd_finding_plan(args, conn, root):
    return _keys_out(plan(_findings(conn), args.keys, args.item, args.actor))


def _cmd_finding_release(args, conn, root):
    if args.outside is not None and args.item is not None:
        raise BoardError("finding release --outside takes finding keys")
    if bool(args.keys) == bool(args.item):
        raise BoardError("finding release takes either finding keys or --item")
    return _keys_out(release(_findings(conn), findings=args.keys, item=args.item, actor=args.actor,
                             outside=args.outside))


def _cmd_finding_resolve(args, conn, root):
    return _keys_out(resolve(_findings(conn), args.item, args.actor))


def _cmd_finding_dismiss(args, conn, root):
    dismiss(_findings(conn), args.key, args.reason, args.actor)
    return {"key": args.key}, f"{args.key}: dismissed"


def _cmd_doc_sync(args, conn, root):
    data = sync_doc(_documents(conn, root), actor=args.actor)
    return data, "; ".join(f"{k} {', '.join(v) or '-'}" for k, v in data.items())


def _cmd_doc_list(args, conn, root):
    rows = list_docs(_documents(conn, root), kind=args.kind, status=args.status)
    if not rows:
        return rows, "(no documents)"
    cells = [[r["kind"], r["status"], "missing" if r["missing"] else "yes" if r["changed_since_approval"] else "-",
              str(r["latest"]), r["path"], r["title"]] for r in rows]
    head = ["KIND", "STATUS", "CHANGED", "VERSIONS", "PATH", "TITLE"]
    widths = [max(len(h), *(len(c[i]) for c in cells)) for i, h in enumerate(head)]
    return rows, "\n".join("  ".join(v.ljust(w) for v, w in zip(line, widths)).rstrip() for line in [head, *cells])


def _cmd_doc_show(args, conn, root):
    data = get_doc(_documents(conn, root), args.ref)
    if args.version:
        data["version"] = args.version
        data["content"] = version_content(_documents(conn, root), args.ref, args.version)
    return data, data["content"].rstrip("\n")


def _cmd_doc_diff(args, conn, root):
    text = diff_doc(_documents(conn, root), args.ref, args.from_n, args.to_n)
    return {"diff": text}, text.rstrip("\n") or "(no changes)"


def _cmd_doc_approve(args, conn, root):
    warning = ""
    closed_tasks = {}
    snap = DocFiles(root).snapshot(args.path)   # a bad path raises here, as approve would
    if snap and snap[0] == "plan":
        closed_tasks = {r[0]: r[1] for r in conn.execute(
            "SELECT plan_task_number, status FROM items WHERE plan_path=? AND status IN ('done','cancelled')",
            (args.path,))}
        if args.repo is None:
            warning = "\nwarning: Files not checked: pass --repo <repo>"
        elif found := files_check(wiring.plans_ports(conn, root, root / args.repo), parse_plan(snap[2], args.path)):
            stale = [f for f in found if f["task"] not in closed_tasks]
            if stale:
                raise BoardError("\n".join(check_line(f) for f in stale))
            warning = "".join(f"\nwarning: {check_line(f)} ({closed_tasks[f['task']]} task)" for f in found)
    data = approve_doc(_documents(conn, root), args.path, by=args.by, actor=args.actor)
    return data, f"{data['path']}: approved v{data['approved_number']} by {args.by}{warning}"


def _cmd_doc_supersede(args, conn, root):
    data = supersede_doc(_documents(conn, root), args.old, args.by, args.actor)
    return data, f"{data['path']}: superseded by {data['superseded_by']}"


# ---- squad-config ---------------------------------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stdin_secret(value):
    """`--secret -` reads the secret from stdin; any other value would leak it through argv, so it is refused
    without echoing it."""
    if value is None:
        return None
    if value != "-":
        raise BoardError("--secret takes only '-' (read from stdin): a secret on the command line leaks")
    secret = clean_secret(sys.stdin.read())
    if secret is None:
        raise BoardError("--secret -: stdin was empty")
    return secret


def _account_line(a):
    where = f"priority {a['priority']}" if a["kind"] == "subscription" else f"{a['protocol']} {a['base_url'] or '-'}"
    state = ("enabled" if a["enabled"] else "disabled") + (f", resting until {a['resting_until']}"
                                                           if a["resting_until"] else "")
    return (f"{a['name']}  {a['kind']}  {where}  secret {a['secret_hint'] or '-'}  {state}  "
            f"models {', '.join(a['models']) or '-'}" + (f" (fast {a['fast_model']})" if a["fast_model"] else ""))


def _profile_line(p):
    return (f"{p['name']}  {p['role']}  {p['level']} #{p['position']}  {p['harness']}  {p['model']}  {p['effort']}  "
            f"account {p['account'] or '-'}" + ("" if p["enabled"] else "  off"))


def _account_out(a):
    return a, _account_line(a)


def _prices(args) -> dict:
    return {key: getattr(args, f"price_{key}") for key in ("input", "output", "cache_read", "cache_write")
            if getattr(args, f"price_{key}") is not None}


def _cmd_sc_show(args, conn, root):
    data = sc.show(conn, _now())
    lines = [f"{k}: {v}" for k, v in data["settings"].items()]
    lines += ["accounts:", *(f"  {_account_line(a)}" for a in data["accounts"])]
    lines += ["profiles:", *(f"  {_profile_line(p)}" for p in data["profiles"])]
    return data, "\n".join(lines)


def _cmd_sc_set(args, conn, root):
    sc.set_setting(conn, args.key, args.value, args.actor)
    value = sc.show(conn, _now())["settings"][args.key]
    return {"key": args.key, "value": value}, f"{args.key}: {value}"


_OFF_HINT = ("{name} is off until it has models and is enabled: "
             "account models {name} --add <model>, then account edit {name} --enable")


def _cmd_sc_account_add(args, conn, root):
    data, text = _account_out(add_account_case.add_account(wiring.accounts_ports(conn), args.name, args.kind, args.actor, protocol=args.protocol,
                                             auth_header=args.auth_header, base_url=args.base_url,
                                             secret=_stdin_secret(args.secret), prices=_prices(args)))
    if args.kind == "subscription":
        text += "\n" + _OFF_HINT.format(name=args.name)
    return data, text


def _cmd_sc_account_edit(args, conn, root):
    fields = {k: getattr(args, k) for k in ("protocol", "auth_header", "base_url", "rename")
              if getattr(args, k) is not None}
    if args.secret is not None:
        fields["secret"] = _stdin_secret(args.secret)
    if args.enabled is not None:
        fields["enabled"] = args.enabled
    if prices := _prices(args):
        fields["prices"] = prices
    return _account_out(edit_account_case.edit_account(wiring.accounts_ports(conn), args.name, args.actor, **fields))


def _cmd_sc_account_remove(args, conn, root):
    remove_account_case.remove_account(wiring.accounts_ports(conn), args.name, args.actor)
    return {"name": args.name, "removed": True}, f"{args.name}: removed"


def _cmd_sc_account_move(args, conn, root):
    move_account_case.move_account(wiring.accounts_ports(conn), args.name, args.priority, args.actor)
    return _cmd_sc_account_list(args, conn, root)


def _cmd_sc_account_list(args, conn, root):
    data = sc.show(conn, _now())["accounts"]
    return data, "\n".join(_account_line(a) for a in data) or "(no accounts)"


def _cmd_sc_account_secret(args, conn, root):
    secret = secret_of_case.secret_of(wiring.accounts_ports(conn), args.name)
    return {"secret": secret}, secret


def _cmd_sc_account_rest(args, conn, root):
    rest_account_case.rest_account(wiring.accounts_ports(conn), args.name, _nullable(args.until), _nullable(args.error), args.actor)
    a = next(a for a in sc.show(conn, _now())["accounts"] if a["name"] == args.name)
    return a, _account_line(a)


def _cmd_sc_account_usage(args, conn, root):
    if args.event != "-":
        raise BoardError("--event takes only '-' (read the stream-json lines from stdin)")
    data = record_case.record(wiring.quota_ports(conn), args.name, sys.stdin.read(), args.actor, _now(),
                              harness=args.harness)
    return data, f"{args.name}: " + (f"limited until {data['resets_at']}" if data["limited"] else "not limited")


def _usage_text(name, usage) -> str:
    def window(w):
        s = usage[w]
        return f"{w} " + ("unknown" if s is None else f"{round(s['utilization'] * 100)}% resets {s['resets_at']}")
    return f"{name}: {window('five_hour')}, {window('seven_day')}"


def _cmd_sc_account_refresh(args, conn, root):
    """Runs outside the CLI transaction (see _run): the read waits on the network."""
    data = refresh_case.refresh(wiring.quota_ports(conn), args.name, args.actor, _now())
    return data, f"{_usage_text(args.name, data['usage'])} (via {data['source']})"


def _cmd_sc_account_models(args, conn, root):
    """With --fetch it runs outside the CLI transaction (see _run): the fetch waits on the network."""
    if args.fetch:
        if args.add or args.remove or args.fast is not None or args.no_fast:
            raise BoardError("--fetch only lists the provider's models: save them with --add in a second call")
        names = fetch_models.for_account(wiring.accounts_ports(conn), args.name)
        return {"models": names}, "\n".join(names) or "(no models)"
    fast = set_models_case.KEEP if args.fast is None and not args.no_fast else args.fast
    return _account_out(set_models_case.set_models(wiring.accounts_ports(conn), args.name, args.actor, add=args.add, remove=args.remove, fast=fast))


def _cmd_sc_profile_add(args, conn, root):
    p = sc.add_profile(conn, args.name, args.role, args.model, args.effort, args.actor, harness=args.harness,
                       account=None if args.no_account else _nullable(args.account), level=args.level)
    return p, _profile_line(p)


def _cmd_sc_profile_edit(args, conn, root):
    fields = {k: getattr(args, k) for k in ("role", "model", "effort", "harness", "account", "rename", "level")
              if getattr(args, k) is not None}
    if "account" in fields:
        fields["account"] = _nullable(fields["account"])   # `--account none` unpins, like --no-account
    if args.no_account:
        fields["account"] = None
    if args.disable or args.enable:
        fields["enabled"] = args.enable
    p = sc.edit_profile(conn, args.name, args.actor, **fields)
    return p, _profile_line(p)


def _cmd_sc_profile_remove(args, conn, root):
    sc.remove_profile(conn, args.name, args.actor)
    return {"name": args.name, "removed": True}, f"{args.name}: removed"


def _cmd_sc_profile_move(args, conn, root):
    sc.move_profile(conn, args.name, args.position, args.actor)
    return _cmd_sc_profile_list(args, conn, root)


def _cmd_sc_profile_list(args, conn, root):
    data = sc.show(conn, _now())["profiles"]
    return data, "\n".join(_profile_line(p) for p in data)


def _cmd_sc_pick(args, conn, root):
    """`pick <profile>` (a forced profile) or `pick --role R --level L` (the first profile of a level that can run)."""
    by_level = args.role is not None or args.level is not None
    if (args.profile is not None) == by_level or (by_level and (args.role is None or args.level is None)):
        raise BoardError("pick takes a profile name, or --role and --level")
    now = _now()
    usage = threshold_usage_case.threshold_usage(wiring.quota_ports(conn), now)
    data = (sc.pick(conn, args.profile, now, threshold_usage=usage) if args.profile is not None
            else sc.pick_for(conn, args.role, args.level, now, threshold_usage=usage))
    return data, f"{data['profile']}: {data['account']} ({data['kind']}) {data['model']} {data['effort']}"


_IMPORT_SETTINGS = {"runner": "runner", "baseBranch": "base_branch", "maxParallel": "max_parallel",
                    "maxAttempts": "max_attempts"}


def _cmd_sc_import_setting(args, conn, root):
    """One-time move of omi-setting.json `squad` onto the board. The file is rewritten last, inside the board
    transaction, so a failed write rolls the board back too."""
    path = Path(root) / ".omi" / "omi-setting.json"
    if not path.is_file():
        return {"imported": False}, "no .omi/omi-setting.json: nothing to import"
    raw = path.read_bytes()
    try:
        setting = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BoardError(f".omi/omi-setting.json: {exc}") from None
    if not isinstance(setting, dict) or "squad" not in setting:
        return {"imported": False}, "no squad section in .omi/omi-setting.json: nothing to import"
    squad = setting["squad"]
    profiles = squad.get("profiles") or {} if isinstance(squad, dict) else None
    if not isinstance(profiles, dict) or not all(isinstance(p, dict) for p in profiles.values()):
        raise BoardError(".omi/omi-setting.json: squad.profiles must map names to objects")
    current = sc.show(conn, _now())
    by_name = lambda profiles: sorted(profiles, key=lambda p: p["name"])   # noqa: E731
    if (current["accounts"] or current["settings"] != sc.DEFAULTS
            or by_name(current["profiles"]) != by_name([*sc.DEFAULT_PROFILES, sc.QUALITY_CONTROL_PROFILE])):
        raise BoardError("the board already holds squad config: import-setting only fills an empty one;"
                         " edit it with squad-config instead")
    for file_key, key in _IMPORT_SETTINGS.items():
        if file_key in squad:
            sc.set_setting(conn, key, squad[file_key], args.actor)
    defaults = [p["name"] for p in sc.DEFAULT_PROFILES]
    for name, p in profiles.items():
        fields = {"role": p.get("role"), "model": p.get("model"), "effort": p.get("effort"),
                  "harness": p.get("harness") or "claudecode"}
        if name in defaults:   # keeps its default level; a default the file leaves out stays as it is (off)
            sc.edit_profile(conn, name, args.actor, enabled=True, **fields)
        else:
            sc.add_profile(conn, name, fields.pop("role"), fields.pop("model"), fields.pop("effort"), args.actor,
                           **fields)
    # The account gets only the models the file's profiles use.
    models = list(dict.fromkeys(str(p.get("model")).strip() for p in profiles.values()))
    account = add_account_case.add_account(wiring.accounts_ports(conn), "default", "subscription", args.actor,
                             secret=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"), models=models)
    rest = {k: v for k, v in setting.items() if k != "squad"}
    try:
        path.with_name(path.name + ".bak").write_bytes(raw)
        path.write_bytes((json.dumps(rest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except OSError as exc:
        raise BoardError(f"cannot write {path}: {exc.strerror}") from None
    data = {"imported": True, "settings": sc.show(conn, _now())["settings"],
            "profiles": [p["name"] for p in sc.show(conn, _now())["profiles"]],
            "account": account["name"], "has_secret": account["has_secret"]}
    text = (f"imported squad settings and profiles {', '.join(data['profiles'])}; account default "
            f"({'with' if account['has_secret'] else 'without'} a secret); backup omi-setting.json.bak")
    if not account["enabled"]:
        text += "\n" + _OFF_HINT.format(name=account["name"])
    return data, text


# ---- parser -----------------------------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="omi_board.py", description="omi-board: the workspace task store")
    parser.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(),
                        help="workspace folder (default CLAUDE_PROJECT_DIR, else cwd)")
    sub = parser.add_subparsers(dest="command", required=True)
    common = _Parser(add_help=False)
    common.add_argument("--json", action="store_true", help="print JSON on stdout")
    common.add_argument("--actor", default="main", help="who makes the change (item_events.actor)")

    def command(name, run, help_text):
        p = sub.add_parser(name, parents=[common], help=help_text)
        p.set_defaults(run=run)
        return p

    command("backup", _cmd_backup, "copy board.db into .omi/board/backups/")

    p = command("web", None, "serve a read-only live view of the board at 127.0.0.1 until Ctrl+C")
    p.add_argument("--port", type=_port, default=8765); p.add_argument("--no-open", action="store_true")

    p = command("add", _cmd_add, "add an item")
    p.add_argument("kind"); p.add_argument("title")
    body = p.add_mutually_exclusive_group()
    body.add_argument("--body", help="must hold the kind's required `## ` sections; none given = the template")
    body.add_argument("--body-file", help="read the body from this file")
    p.add_argument("--priority", default="p2"); p.add_argument("--risk"); p.add_argument("--level")
    p.add_argument("--repo"); p.add_argument("--parent")

    command("template", _cmd_template, "print the body template of a kind").add_argument("kind")

    command("show", _cmd_show, "show one item").add_argument("key")

    p = command("list", _cmd_list, "list items")
    for flag in ("status", "stage", "kind", "assignee", "milestone", "label", "repo"):
        p.add_argument(f"--{flag}")

    p = command("edit", _cmd_edit, "change item fields ('none' clears risk, level, repo, parent, milestone)")
    p.add_argument("key")
    for flag in ("title", "body", "priority", "risk", "level", "estimate", "repo", "parent", "milestone"):
        p.add_argument(f"--{flag}")
    p.add_argument("--file", action="append", type=_file_arg, metavar="<create|modify|test>:<path>|none",
                   help="replace the item's Files (repeatable; repeated paths dropped); 'none' clears them")

    p = command("move", _cmd_move, "set status or stage (stage also sets its status)")
    p.add_argument("key")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--status"); group.add_argument("--stage")
    p.add_argument("--reason", help="required with --status cancelled")

    p = command("assign", _cmd_assign, "set the assignee ('none' clears)")
    p.add_argument("key"); p.add_argument("who")

    command("history", _cmd_history, "list an item's field changes").add_argument("key")

    p = command("label", _cmd_label, "add (or --remove) a label")
    p.add_argument("key"); p.add_argument("label"); p.add_argument("--remove", action="store_true")

    p = command("link", _cmd_link, "link a spec, plan, design, branch or pr")
    p.add_argument("key"); p.add_argument("kind"); p.add_argument("target")

    p = command("depend", _cmd_depend, "KEY depends on ON_KEY (or --remove)")
    p.add_argument("key"); p.add_argument("on_key"); p.add_argument("--remove", action="store_true")

    p = command("milestone", _cmd_milestone, "milestone add|list|close")
    p.add_argument("action", choices=("add", "list", "close")); p.add_argument("name", nargs="?")
    p.add_argument("--due", help="YYYY-MM-DD")

    p = command("import-plan", _cmd_import_plan, "import or re-import a plan as a feature and its tasks")
    p.add_argument("plan"); p.add_argument("--repo", help="repo path the tasks belong to, e.g. sandbox/api")

    p = command("files-check", _cmd_files_check, "list tests that use a task's modified files but are not in its Files")
    p.add_argument("plan"); p.add_argument("--repo", required=True, help="repo path, e.g. sandbox/api")

    command("lock", _cmd_lock, "lock all of an item's files, or none").add_argument("key")
    command("unlock", _cmd_unlock, "release an item's file locks").add_argument("key")
    command("locks", _cmd_locks, "list held file locks")

    p = command("queue", _cmd_queue, "merge queue: add|next|requeue|done <KEY>, list")
    p.add_argument("action", choices=("add", "next", "requeue", "done", "list")); p.add_argument("key", nargs="?")

    p = command("agent-run", _cmd_agent_run, "agent-run start|add <KEY> [--run <id>] [--slot ... --outcome], list [<KEY>]")
    p.add_argument("action", choices=("start", "add", "list")); p.add_argument("key", nargs="?")
    for flag in ("slot", "profile", "harness", "model", "effort", "session", "outcome", "account"):
        p.add_argument(f"--{flag}")
    for flag in ("input-tokens", "output-tokens", "cache-read-tokens", "cache-creation-tokens", "duration-ms"):
        p.add_argument(f"--{flag}", type=int)
    p.add_argument("--cost", type=float, help="USD")
    p.add_argument("--run", dest="run_id", type=int, help="add: update this run (from start) instead of inserting")
    p.add_argument("--skills", help='JSON object of skill name -> count, e.g. \'{"omi-skills:execute": 1}\'')

    finding = sub.add_parser("finding", help="findings that do not block a merge")
    fsub = finding.add_subparsers(dest="finding_action", required=True)

    def finding_command(name, run, help_text):
        fp = fsub.add_parser(name, parents=[common], help=help_text)
        fp.set_defaults(run=run)
        return fp

    p = finding_command("add", _cmd_finding_add, "record findings: --from a file of quick review lines, or one by flags")
    p.add_argument("--item"); p.add_argument("--repo"); p.add_argument("--from", dest="source")
    p.add_argument("--file"); p.add_argument("--line", help="N or N-M"); p.add_argument("--severity"); p.add_argument("--text")
    p = finding_command("list", _cmd_finding_list, "list findings")
    for flag in ("status", "repo", "file", "item"):
        p.add_argument(f"--{flag}")
    finding_command("show", _cmd_finding_show, "show one finding").add_argument("key")
    finding_command("match", _cmd_finding_match, "open nit findings on an item's own files (max 3)").add_argument("key")
    p = finding_command("plan", _cmd_finding_plan, "open -> planned, to be fixed by --item")
    p.add_argument("keys", nargs="+"); p.add_argument("--item", required=True)
    p = finding_command("release", _cmd_finding_release, "planned -> open, by keys or --item")
    p.add_argument("keys", nargs="*"); p.add_argument("--item")
    p.add_argument("--outside", metavar="PATH", help="mark each finding as needing PATH, outside the task's Files")
    finding_command("resolve", _cmd_finding_resolve, "the item's planned findings -> fixed").add_argument("--item", required=True)
    p = finding_command("dismiss", _cmd_finding_dismiss, "won't fix, with a reason")
    p.add_argument("key"); p.add_argument("--reason", required=True)

    doc = sub.add_parser("doc", help="specs, plans and designs of docs/ with versions and approval")
    dsub = doc.add_subparsers(dest="doc_action", required=True)

    def doc_command(name, run, help_text):
        dp = dsub.add_parser(name, parents=[common], help=help_text)
        dp.set_defaults(run=run)
        return dp

    doc_command("sync", _cmd_doc_sync, "snapshot docs/ files; a new version only when the sha256 changes")
    p = doc_command("list", _cmd_doc_list, "list documents")
    p.add_argument("--kind"); p.add_argument("--status")
    p = doc_command("show", _cmd_doc_show, "print a document's content (latest, or --version)")
    p.add_argument("ref"); p.add_argument("--version", type=int)
    p = doc_command("diff", _cmd_doc_diff, "unified diff, default approved -> latest")
    p.add_argument("ref"); p.add_argument("--from", dest="from_n", type=int); p.add_argument("--to", dest="to_n", type=int)
    p = doc_command("approve", _cmd_doc_approve, "sync a path, then approve its latest version")
    p.add_argument("path"); p.add_argument("--by", default="user")
    p.add_argument("--repo", help="repo path for a plan's Files check, e.g. sandbox/api")
    p = doc_command("supersede", _cmd_doc_supersede, "mark OLD superseded by another document")
    p.add_argument("old"); p.add_argument("--by", required=True)

    squad = sub.add_parser("squad-config", help="omi-squad settings, accounts and profiles (secrets by stdin)")
    ssub = squad.add_subparsers(dest="squad_action", required=True)

    def leaf(subparsers, name, run, help_text):
        sp = subparsers.add_parser(name, parents=[common], help=help_text)
        sp.set_defaults(run=run)
        return sp

    leaf(ssub, "show", _cmd_sc_show, "settings, accounts (secret hints only) and profiles")
    p = leaf(ssub, "set", _cmd_sc_set, f"set one of {', '.join(sc.DEFAULTS)}")
    p.add_argument("key"); p.add_argument("value")

    account = ssub.add_parser("account", help="subscription and api accounts")
    asub = account.add_subparsers(dest="account_action", required=True)

    def account_fields(ap, edit):
        ap.add_argument("name")
        if not edit:
            ap.add_argument("--kind", required=True, choices=KINDS)
        ap.add_argument("--protocol"); ap.add_argument("--auth-header"); ap.add_argument("--base-url")
        ap.add_argument("--secret", help="only '-': read the secret from stdin")
        for price in ("input", "output", "cache-read", "cache-write"):
            ap.add_argument(f"--price-{price}", type=float, help="USD per million tokens")

    account_fields(leaf(asub, "add", _cmd_sc_account_add, "add an account"), edit=False)
    p = leaf(asub, "edit", _cmd_sc_account_edit, "change an account")
    account_fields(p, edit=True)
    p.add_argument("--rename")
    state = p.add_mutually_exclusive_group()
    state.add_argument("--enable", dest="enabled", action="store_const", const=True)
    state.add_argument("--disable", dest="enabled", action="store_const", const=False)
    leaf(asub, "remove", _cmd_sc_account_remove, "remove an account").add_argument("name")
    p = leaf(asub, "move", _cmd_sc_account_move, "set a subscription's priority (1 = tried first)")
    p.add_argument("name"); p.add_argument("priority")
    leaf(asub, "list", _cmd_sc_account_list, "list accounts")
    leaf(asub, "secret", _cmd_sc_account_secret, "print an account's secret").add_argument("name")
    p = leaf(asub, "rest", _cmd_sc_account_rest, "mark an account resting until a time ('none' clears)")
    p.add_argument("name"); p.add_argument("--until", required=True); p.add_argument("--error", required=True)
    p = leaf(asub, "usage", _cmd_sc_account_usage, "record the rate_limit_event lines of a run (stdin)")
    p.add_argument("name"); p.add_argument("--event", required=True, help="only '-': stream-json lines on stdin")
    p.add_argument("--harness", default="claudecode", help="the harness whose event lines these are")
    leaf(asub, "refresh", _cmd_sc_account_refresh,
         "read an account's quota now (usage endpoint, else a max_tokens 0 messages call)").add_argument("name")
    p = leaf(asub, "models", _cmd_sc_account_models, "add or remove an account's models, set its fast model")
    p.add_argument("name")
    p.add_argument("--add", action="append", default=[]); p.add_argument("--remove", action="append", default=[])
    p.add_argument("--fetch", action="store_true", help="print the provider's model names (saves nothing)")
    fast = p.add_mutually_exclusive_group()
    fast.add_argument("--fast"); fast.add_argument("--no-fast", action="store_true")

    profile = ssub.add_parser("profile", help="agent profiles: role, harness, model, effort, pinned account")
    psub = profile.add_subparsers(dest="profile_action", required=True)

    def profile_fields(pp, edit):
        pp.add_argument("name")
        for flag in ("role", "model", "effort"):
            pp.add_argument(f"--{flag}", required=not edit)
        pp.add_argument("--harness", default=None if edit else "claudecode")
        pp.add_argument("--level", default=None if edit else "medium", help="low, medium or high")
        pin = pp.add_mutually_exclusive_group()
        pin.add_argument("--account", help="pin an account ('none' unpins)")
        pin.add_argument("--no-account", action="store_true")

    profile_fields(leaf(psub, "add", _cmd_sc_profile_add, "add a profile"), edit=False)
    p = leaf(psub, "edit", _cmd_sc_profile_edit, "change a profile")
    profile_fields(p, edit=True)
    p.add_argument("--rename")
    onoff = p.add_mutually_exclusive_group()
    onoff.add_argument("--disable", action="store_true", help="turn the profile off: runs never pick it")
    onoff.add_argument("--enable", action="store_true", help="turn the profile back on")
    leaf(psub, "remove", _cmd_sc_profile_remove, "remove a profile").add_argument("name")
    p = leaf(psub, "move", _cmd_sc_profile_move, "set a profile's position inside its role + level (1 = tried first)")
    p.add_argument("name"); p.add_argument("position")
    leaf(psub, "list", _cmd_sc_profile_list, "list profiles")

    p = leaf(ssub, "pick", _cmd_sc_pick, "the profile and account a run uses now: by profile name, or the first"
             " profile of --role and --level that can run ('quota:' error when none)")
    p.add_argument("profile", nargs="?"); p.add_argument("--role"); p.add_argument("--level")
    leaf(ssub, "import-setting", _cmd_sc_import_setting,
         "move .omi/omi-setting.json `squad` onto an empty board (backup omi-setting.json.bak). "
         "Run it only once omi-squad reads its config from the board.")
    return parser


def _run(args, root: Path):
    if args.run in (_cmd_backup, _cmd_template, _cmd_files_check):   # backup opens its own connection; template and files-check need no board
        return args.run(args, None, root)
    conn = open_board(root)
    try:
        if args.run is _cmd_sc_account_refresh or getattr(args, "fetch", False):   # never hold the lock while waiting
            return args.run(args, conn, root)
        with transaction(conn):
            return args.run(args, conn, root)
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        if args.command == "web":   # like backup, it opens its own (read-only) connections
            from . import web
            web.serve(Path(args.root), args.port, not args.no_open)
            return 0
        data, text = _run(args, Path(args.root))
    except BoardError as exc:
        print(f"omi-board: {exc}", file=sys.stderr)
        return 1
    except RootError as exc:
        print(f"omi-board: {exc}", file=sys.stderr)
        return 2
    except sqlite3.OperationalError as exc:
        if "locked" not in str(exc) and "busy" not in str(exc):
            raise
        print(f"omi-board: database busy, retry: {exc}", file=sys.stderr)
        return 3   # another process held the write lock past busy_timeout; nothing was written
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text:
        print(text)
    return 0
