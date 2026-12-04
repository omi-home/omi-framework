"""omi-board CLI: commands map to feature modules; output is a table or, with --json, JSON on stdout.

Each handler gets (args, conn, root) inside one BEGIN IMMEDIATE transaction and returns (json data, text).
"""
import argparse
import json
import os
import sys
from pathlib import Path

from . import agent_runs, coordination, items, milestones, plan_import, store
from .store import BoardError, RootError

NONE_WORDS = ("none", "")


class _Parser(argparse.ArgumentParser):
    """Usage errors are user errors: exit 1 with one line, like every other bad value."""

    def error(self, message):
        raise BoardError(message)


def _nullable(value):
    """`--risk none` clears a nullable field."""
    return None if value is not None and value.lower() in NONE_WORDS else value


def _table(rows: list[dict]) -> str:
    if not rows:
        return "(no items)"
    cols = ("key", "status", "stage", "kind", "title")
    cells = [[str(r[c] or "-") for c in cols] for r in rows]
    widths = [max(len(c.upper()), *(len(row[i]) for row in cells)) for i, c in enumerate(cols)]
    lines = ["  ".join(c.upper().ljust(w) for c, w in zip(cols, widths)).rstrip()]
    lines += ["  ".join(v.ljust(w) for v, w in zip(row, widths)).rstrip() for row in cells]
    return "\n".join(lines)


def _show_text(data: dict) -> str:
    return "\n".join(f"{name}: {json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value}"
                     for name, value in data.items())


# ---- handlers ---------------------------------------------------------------------------------------------

def _cmd_backup(args, conn, root):
    path = store.backup(root)
    return {"path": path.as_posix()}, path.as_posix()


def _cmd_add(args, conn, root):
    key = items.add_item(conn, store.id_prefix(root), args.kind, args.title, body=args.body or "",
                         priority=args.priority, risk=args.risk, repo=args.repo, parent=args.parent, actor=args.actor)
    return {"key": key}, key


def _cmd_show(args, conn, root):
    data = items.item_dict(conn, items.get_item(conn, args.key), full=True)
    return data, _show_text(data)


def _cmd_list(args, conn, root):
    rows = items.list_items(conn, status=args.status, stage=args.stage, kind=args.kind, assignee=args.assignee,
                            milestone=args.milestone, label=args.label, repo=args.repo)
    data = [items.item_dict(conn, r) for r in rows]
    return data, _table(data)


def _cmd_edit(args, conn, root):
    fields = {name: getattr(args, name) for name in ("title", "body", "priority", "estimate")
              if getattr(args, name) is not None}
    fields.update({name: _nullable(getattr(args, name)) for name in ("risk", "repo", "parent", "milestone")
                   if getattr(args, name) is not None})
    return _changed(args.key, items.set_fields(conn, args.key, args.actor, **fields))


def _cmd_move(args, conn, root):
    fields = {"status": args.status} if args.status else {"stage": args.stage}
    return _changed(args.key, items.set_fields(conn, args.key, args.actor, **fields))


def _cmd_assign(args, conn, root):
    return _changed(args.key, items.set_fields(conn, args.key, args.actor, assignee=_nullable(args.who)))


def _cmd_history(args, conn, root):
    data = items.history(conn, args.key)
    text = "\n".join(f"{e['at']}  {e['actor']}  {e['field']}: {e['old']} -> {e['new']}" for e in data)
    return data, text


def _changed(key, changed):
    return {"key": key, "changed": changed}, f"{key}: {', '.join(changed) or 'no change'}"


def _cmd_label(args, conn, root):
    if args.remove:
        done = items.remove_label(conn, args.key, args.label, args.actor)
    else:
        done = items.add_label(conn, args.key, args.label, args.actor)
    return _changed(args.key, ["label"] if done else [])


def _cmd_link(args, conn, root):
    return _changed(args.key, ["link"] if items.add_link(conn, args.key, args.kind, args.target, args.actor) else [])


def _cmd_depend(args, conn, root):
    if args.remove:
        done = items.remove_dependency(conn, args.key, args.on_key, args.actor)
    else:
        done = items.add_dependency(conn, args.key, args.on_key, args.actor)
    return _changed(args.key, ["depends_on"] if done else [])


def _milestone_text(m):
    return f"{m['name']}  {m['state']}  due {m['due_date'] or '-'}  open {m['open_items']}  done {m['done_items']}"


def _cmd_milestone(args, conn, root):
    if args.action != "list" and not args.name:
        raise BoardError(f"milestone {args.action} needs a name")
    if args.action == "add":
        data = milestones.add_milestone(conn, args.name, args.due)
    elif args.action == "close":
        data = milestones.close_milestone(conn, args.name)
    else:
        data = milestones.list_milestones(conn)
        return data, "\n".join(_milestone_text(m) for m in data) or "(no milestones)"
    return data, _milestone_text(data)


def _cmd_import_plan(args, conn, root):
    if conn.execute("SELECT 1 FROM items LIMIT 1").fetchone():
        store.backup(root)   # snapshot of the committed board, taken before this transaction writes
    data = plan_import.import_plan(conn, root, Path(args.plan), repo=args.repo, actor=args.actor)
    text = (f"feature {data['feature']}; created {', '.join(data['created']) or '-'}; "
            f"updated {', '.join(data['updated']) or '-'}")
    if data["missing"]:
        text += f"; in the board but not in the plan: Task {', Task '.join(map(str, data['missing']))}"
    return data, text


def _cmd_lock(args, conn, root):
    paths = coordination.lock(conn, args.key, args.actor)
    return {"key": args.key, "paths": paths}, f"{args.key} holds {', '.join(paths) or 'no files'}"


def _cmd_unlock(args, conn, root):
    paths = coordination.unlock(conn, args.key, args.actor)
    return {"key": args.key, "paths": paths}, f"{args.key} released {', '.join(paths) or 'nothing'}"


def _cmd_locks(args, conn, root):
    data = coordination.locks(conn)
    return data, "\n".join(f"{l['repo'] or '.'}/{l['path']}  {l['key']}" for l in data) or "(no locks)"


def _cmd_queue(args, conn, root):
    if args.action == "list":
        data = coordination.queue_list(conn)
        return data, "\n".join(f"{q['position']}. {q['key']}  {q['state']}" for q in data) or "(queue empty)"
    if args.action == "next":
        key = coordination.queue_next(conn, args.actor)
        if key is None:
            raise BoardError("merge queue empty or busy")
        return {"key": key}, key
    if not args.key:
        raise BoardError(f"queue {args.action} needs an item key")
    {"add": coordination.queue_add, "requeue": coordination.queue_requeue,
     "done": coordination.queue_done}[args.action](conn, args.key, args.actor)
    return {"key": args.key}, f"{args.key}: queue {args.action}"


def _cmd_agent_run(args, conn, root):
    if args.action == "add":
        if not args.key:
            raise BoardError("agent-run add needs an item key")
        fields = {column: getattr(args, column) for column in agent_runs.COLUMNS
                  if column not in ("harness_session", "cost_usd") and getattr(args, column) is not None}
        fields.update({c: v for c, v in (("harness_session", args.session), ("cost_usd", args.cost)) if v is not None})
        run_id = agent_runs.add_run(conn, args.key, **fields)
        return {"key": args.key, "run": run_id}, f"{args.key}: run {run_id} recorded"
    data = {"runs": agent_runs.list_runs(conn, args.key), "totals": agent_runs.totals(conn, args.key)}
    t = data["totals"]
    text = (f"{t['runs']} runs, input {t['input_tokens']}, output {t['output_tokens']}, "
            f"cache read {t['cache_read_tokens']}, cache creation {t['cache_creation_tokens']}, ${t['cost_usd']}")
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

    p = command("add", _cmd_add, "add an item")
    p.add_argument("kind"); p.add_argument("title")
    p.add_argument("--body"); p.add_argument("--priority", default="p2"); p.add_argument("--risk")
    p.add_argument("--repo"); p.add_argument("--parent")

    command("show", _cmd_show, "show one item").add_argument("key")

    p = command("list", _cmd_list, "list items")
    for flag in ("status", "stage", "kind", "assignee", "milestone", "label", "repo"):
        p.add_argument(f"--{flag}")

    p = command("edit", _cmd_edit, "change item fields ('none' clears risk, repo, parent, milestone)")
    p.add_argument("key")
    for flag in ("title", "body", "priority", "risk", "estimate", "repo", "parent", "milestone"):
        p.add_argument(f"--{flag}")

    p = command("move", _cmd_move, "set status or stage (stage also sets its status)")
    p.add_argument("key")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--status"); group.add_argument("--stage")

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

    command("lock", _cmd_lock, "lock all of an item's files, or none").add_argument("key")
    command("unlock", _cmd_unlock, "release an item's file locks").add_argument("key")
    command("locks", _cmd_locks, "list held file locks")

    p = command("queue", _cmd_queue, "merge queue: add|next|requeue|done <KEY>, list")
    p.add_argument("action", choices=("add", "next", "requeue", "done", "list")); p.add_argument("key", nargs="?")

    p = command("agent-run", _cmd_agent_run, "agent-run add <KEY> [--slot ... --outcome], list [<KEY>]")
    p.add_argument("action", choices=("add", "list")); p.add_argument("key", nargs="?")
    for flag in ("slot", "profile", "harness", "model", "effort", "session", "outcome"):
        p.add_argument(f"--{flag}")
    for flag in ("input-tokens", "output-tokens", "cache-read-tokens", "cache-creation-tokens", "duration-ms"):
        p.add_argument(f"--{flag}", type=int)
    p.add_argument("--cost", type=float, help="USD")
    return parser


def _run(args, root: Path):
    if args.run is _cmd_backup:   # backup opens its own connection and must not hold a write transaction
        return args.run(args, None, root)
    conn = store.open_board(root)
    try:
        with store.transaction(conn):
            return args.run(args, conn, root)
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        data, text = _run(args, Path(args.root))
    except BoardError as exc:
        print(f"omi-board: {exc}", file=sys.stderr)
        return 1
    except RootError as exc:
        print(f"omi-board: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text:
        print(text)
    return 0
