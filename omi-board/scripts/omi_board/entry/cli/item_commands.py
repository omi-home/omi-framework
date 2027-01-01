import sqlite3
import sys

from ...findings.use_cases import lifecycle
from ...items.domain import catalog, sections
from ...items.use_cases import add_files as add_files_case, add_item as add_item_case, cancel_tree as cancel_tree_case, delete_items as delete_items_case, dependencies, hand_over as hand_over_case, history as history_case, labels, links, list_items as list_items_case, move_items as move_items_case, read_deleted, set_fields, set_files, set_plan_review, show_item, template as template_case
from ...plans.domain.plan_parser import parse_plan
from ...shared.adapters.sqlite.backup import backup
from ...shared.adapters.sqlite.connection import open_board
from ...shared.adapters.workspace_root import id_prefix
from ...shared.domain.errors import BoardError
from ...shared.domain.task_number import join
from .. import wiring
from .args import _file_arg, _nullable, _read_text
from .output import _changed, _keys_out, _show_text, _table

_LIST_STATUSES = ("ready", "waiting", *catalog.STATUSES)


def _warn(warnings):
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)


def _cmd_add(args, conn, root):
    p = wiring.items_ports(conn, root)
    body = _read_text(args.body_file) if args.body_file is not None else args.body
    if body is None:
        body = template_case.template(p, args.kind)
    elif missing := sections.missing_sections(template_case.template(p, args.kind), body):
        raise BoardError(f"{args.kind} body is missing section {', '.join(missing)}; see `template {args.kind}` for the sections")
    given = getattr(args, "file", None)
    if given is not None and any(action == "none" for action, _ in given):
        raise BoardError("add: --file needs <create|modify|test>:<path>")
    key = add_item_case.add_item(p, id_prefix(root), args.kind, args.title, body=body, priority=args.priority, risk=args.risk, level=args.level, repo=args.repo, parent=args.parent, actor=args.actor)
    if given:
        set_files.set_files(p, key, list(given), args.actor)
    return {"key": key}, key


def _cmd_show(args, conn, root):
    p = wiring.items_ports(conn, root)
    try:
        row = show_item.get_item(p, args.key)
    except BoardError:
        deleted = read_deleted.get_deleted(p, args.key)
        if deleted is None:
            raise
        date = deleted["deleted_at"][:10]
        text = (f"{deleted['key']} deleted {date} by {deleted['actor']}: {deleted['reason']}\n"
                f"kind: {deleted['kind']}\ntitle: {deleted['title']}")
        return {"key": deleted["key"], "deleted": dict(deleted)}, text
    data = show_item.item_dict(p, row, full=True)
    data["feedback"] = wiring.field_feedback_ports(conn).reports.former_of(row["id"])
    text = _show_text({**{k: v for k, v in data.items() if k != "feedback"},
                       "title": catalog.tagged(data["kind"], data["title"])})
    if data["feedback"] is not None:
        text = f"{args.key} is now {data['feedback']}\n" + text
    return data, text


def _cmd_template(args, conn, root):
    text = template_case.template(wiring.items_ports(conn, root), args.kind)
    return {"kind": args.kind, "template": text}, text.rstrip("\n")


def _cmd_list(args, conn, root):
    p = wiring.items_ports(conn, root)
    if getattr(args, "deleted", False):
        if any(getattr(args, flag, None) is not None
               for flag in ("status", "stage", "kind", "assignee", "milestone", "label", "repo")):
            raise BoardError("--deleted takes no other filter")
        rows = [dict(r) for r in read_deleted.list_deleted(p)]
        text = ("\n".join(f"{d['key']} deleted {d['deleted_at'][:10]} by {d['actor']}: {d['reason']}"
                          for d in rows) or "(no deleted items)")
        return rows, text
    catalog.check_value("status", args.status, _LIST_STATUSES)
    stored = "todo" if args.status in ("ready", "waiting") else args.status
    rows = list_items_case.list_items(p, status=stored, stage=args.stage, kind=args.kind, assignee=args.assignee, milestone=args.milestone, label=args.label, repo=args.repo)
    waits = show_item.waits_for(p)
    data = [show_item.item_dict(p, r, waits=waits) for r in rows]
    if args.status in ("ready", "waiting"):
        data = [d for d in data if bool(d["waits_for"]) == (args.status == "waiting")]
    return data, _table(data)


def _cmd_edit(args, conn, root):
    p = wiring.items_ports(conn, root)
    fields = {name: getattr(args, name) for name in ("title", "body", "priority", "estimate")
              if getattr(args, name) is not None}
    fields.update({name: _nullable(getattr(args, name)) for name in ("risk", "level", "repo", "parent", "milestone")
                   if getattr(args, name) is not None})
    has_parent = "parent" in fields
    parent = fields.pop("parent", None)
    changed = set_fields.set_fields(p, args.key, args.actor, **fields)
    if has_parent:
        moves, warnings = move_items_case.move_items(p, [args.key], parent, args.actor)
        changed.extend(moves[0]["changed"])
        _warn(warnings)
    given = getattr(args, "file", None)
    if given is not None:
        files = [] if any(action == "none" for action, _ in given) else list(given)
        if set_files.set_files(p, args.key, files, args.actor):
            changed.append("files")
    return _changed(args.key, changed)


def _cmd_move(args, conn, root):
    p = wiring.items_ports(conn, root)
    if args.children:
        if len(args.keys) != 1 or args.status != "cancelled":
            raise BoardError("move <KEY> --status cancelled --reason TEXT [--children]: --children is only for cancelling one item")
        return _keys_out(cancel_tree_case.cancel_tree(p, args.keys[0], args.reason, True, args.actor))
    if args.parent is not None:
        if args.reason is not None:
            raise BoardError("a cancel reason needs --status cancelled")
        changes, warnings = move_items_case.move_items(p, args.keys, _nullable(args.parent), args.actor)
        _warn(warnings)
        if len(args.keys) == 1:
            return _changed(args.keys[0], changes[0]["changed"])
        return changes, "\n".join(f"{c['key']}: {', '.join(c['changed']) or 'no change'}" for c in changes)
    if len(args.keys) > 1:
        raise BoardError("move <KEY>... takes --parent; --status and --stage take one key")
    fields = {"status": args.status} if args.status is not None else {"stage": args.stage}
    if args.status == "cancelled":
        cancel_tree_case.check_tree(p, args.keys[0], args.reason, False)
    return _changed(args.keys[0], set_fields.set_fields(p, args.keys[0], args.actor, reason=args.reason, **fields))


def _still_in_plan(root, rows):
    warnings = []
    for row in rows:
        plan = row["plan_path"]
        if not row["plan_task_number"] or not plan:
            continue
        number = join(row["plan_task_number"], row["plan_sub_number"])
        path = root / plan
        try:
            parsed = parse_plan(path.read_text(encoding="utf-8"), plan)
        except (OSError, BoardError, UnicodeDecodeError):
            continue
        if any(task["number"] == number for task in parsed["tasks"]):
            warnings.append(f"{row['key']} is still Task {number} of {plan}: import-plan will create it again")
    return warnings


def _cmd_delete(args, conn, root):
    if not (args.reason and args.reason.strip()):
        raise BoardError("delete needs a reason (--reason <text>)")
    conn = open_board(root)
    try:
        p = wiring.items_ports(conn, root)
        ordered = delete_items_case.check_delete(p, args.keys, args.children)
        warnings = _still_in_plan(root, ordered)
        if args.dry_run:
            _warn(warnings)
            keys = [r["key"] for r in ordered]
            return {"deleted": keys, "backup": None, "dry_run": True}, f"deleted: {', '.join(keys)}\nbackup: none"
        try:
            path = backup(root).as_posix()
        except (OSError, sqlite3.Error) as exc:
            if isinstance(exc, sqlite3.Error) and ("locked" in str(exc) or "busy" in str(exc)):
                raise
            raise BoardError(f"delete could not back up the board: {exc}") from exc
        keys = delete_items_case.delete_items(p, args.keys, args.children, args.reason, args.actor)
        _warn(warnings)
        return {"deleted": keys, "backup": path, "dry_run": False}, f"deleted: {', '.join(keys)}\nbackup: {path}"
    finally:
        conn.close()


def _cmd_plan_review(args, conn, root):
    state = None if args.state == "none" else args.state
    return _changed(args.key, set_plan_review.set_plan_review(wiring.items_ports(conn, root), args.key, state, args.findings, args.actor))


def _cmd_assign(args, conn, root):
    return _changed(args.key, set_fields.set_fields(wiring.items_ports(conn, root), args.key, args.actor, assignee=_nullable(args.who)))


def _cmd_history(args, conn, root):
    data = history_case.history(wiring.items_ports(conn, root), args.key)
    text = "\n".join(f"{e['at']}  {e['actor']}  {e['field']}: {e['old']} -> {e['new']}" for e in data)
    return data, text


def _cmd_label(args, conn, root):
    if args.remove:
        done = labels.remove_label(wiring.items_ports(conn, root), args.key, args.label, args.actor)
    else:
        done = labels.add_label(wiring.items_ports(conn, root), args.key, args.label, args.actor)
    return _changed(args.key, ["label"] if done else [])


def _cmd_link(args, conn, root):
    return _changed(args.key, ["link"] if links.add_link(wiring.items_ports(conn, root), args.key, args.kind, args.target, args.actor) else [])


def _cmd_depend(args, conn, root):
    if args.remove:
        done = dependencies.remove_dependency(wiring.items_ports(conn, root), args.key, args.on_key, args.actor)
    else:
        done = dependencies.add_dependency(wiring.items_ports(conn, root), args.key, args.on_key, args.actor)
    return _changed(args.key, ["depends_on"] if done else [])


def _cmd_hand_over(args, conn, root):
    p = wiring.items_ports(conn, root)
    hand_over_case.hand_over(p, args.key, args.to, args.actor)
    findings = wiring.findings_ports(conn)
    released = lifecycle.release(findings, item=args.key, actor=args.actor)
    if released:
        lifecycle.plan(findings, released, args.to, args.actor)
    return {"key": args.key, "to": args.to}, f"{args.key} handed over to {args.to}"


def _cmd_files_add(args, conn, root):
    added = add_files_case.add_files(wiring.items_ports(conn, root), args.key, args.paths, args.reason, args.actor)
    return {"key": args.key, "added": added}, ", ".join(added) or f"{args.key}: no files added"


def register(sub, common, command):
    files = sub.add_parser("files", help="a task's Files")
    fsub = files.add_subparsers(dest="files_action", required=True)

    def files_command(name, run, help_text):
        fp = fsub.add_parser(name, parents=[common], help=help_text)
        fp.set_defaults(run=run)
        return fp

    p = files_command("add", _cmd_files_add, "add paths to a task's Files (scope origin), with a reason")
    p.add_argument("key"); p.add_argument("paths", nargs="+")
    p.add_argument("--reason", required=True)
    p = command("add", _cmd_add, "add an item")
    p.add_argument("kind"); p.add_argument("title")
    body = p.add_mutually_exclusive_group()
    body.add_argument("--body", help="must hold the kind's required `## ` sections; none given = the template")
    body.add_argument("--body-file", help="read the body from this file")
    p.add_argument("--priority", default="p2"); p.add_argument("--risk"); p.add_argument("--level")
    p.add_argument("--repo"); p.add_argument("--parent")
    p.add_argument("--file", action="append", type=_file_arg, metavar="<create|modify|test>:<path>",
                   help="add the item's Files (repeatable; repeated paths dropped)")

    command("template", _cmd_template, "print the body template of a kind").add_argument("kind")
    command("show", _cmd_show, "show one item").add_argument("key")

    p = command("list", _cmd_list, "list items")
    for flag in ("status", "stage", "kind", "assignee", "milestone", "label", "repo"):
        p.add_argument(f"--{flag}")
    p.add_argument("--deleted", action="store_true", help="list deleted items, newest first")

    p = command("edit", _cmd_edit, "change item fields ('none' clears risk, level, repo, parent, milestone)")
    p.add_argument("key")
    for flag in ("title", "body", "priority", "risk", "level", "estimate", "repo", "parent", "milestone"):
        p.add_argument(f"--{flag}")
    p.add_argument("--file", action="append", type=_file_arg, metavar="<create|modify|test>:<path>|none",
                   help="replace the item's Files (repeatable; repeated paths dropped); 'none' clears them")

    p = command("move", _cmd_move, "set status or stage, or move one or several items under a parent")
    p.add_argument("keys", nargs="+")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--parent", help="a parent key or none (several keys take only --parent)")
    group.add_argument("--status"); group.add_argument("--stage")
    p.add_argument("--reason", help="required with --status cancelled")
    p.add_argument("--children", action="store_true", help="with --status cancelled, cancel open children too")

    p = command("delete", _cmd_delete, "delete cancelled items, after backing up the board")
    p.add_argument("keys", nargs="+")
    p.add_argument("--reason", required=True)
    p.add_argument("--children", action="store_true", help="delete cancelled children too")
    p.add_argument("--dry-run", action="store_true", help="list what would go and change nothing")

    p = command("plan-review", _cmd_plan_review, "record a parent's plan review")
    p.add_argument("key"); p.add_argument("state"); p.add_argument("--findings", type=int)

    p = command("assign", _cmd_assign, "set the assignee ('none' clears)")
    p.add_argument("key"); p.add_argument("who")

    command("history", _cmd_history, "list an item's field changes").add_argument("key")

    p = command("label", _cmd_label, "add (or --remove) a label")
    p.add_argument("key"); p.add_argument("label"); p.add_argument("--remove", action="store_true")

    p = command("link", _cmd_link, "link a spec, plan, design, branch or pr")
    p.add_argument("key"); p.add_argument("kind"); p.add_argument("target")

    p = command("depend", _cmd_depend, "KEY depends on ON_KEY (or --remove)")
    p.add_argument("key"); p.add_argument("on_key"); p.add_argument("--remove", action="store_true")

    hand_help = "hand a stopped item's work over to its sub-task (used by omi-squad split, not for use by hand)"
    p = command("hand-over", _cmd_hand_over, hand_help)
    p.description = hand_help
    p.add_argument("key"); p.add_argument("to")
