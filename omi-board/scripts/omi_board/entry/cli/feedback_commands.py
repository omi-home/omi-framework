import json
from types import SimpleNamespace

from ...field_feedback.adapters.sqlite_reports import SqliteReports
from ...field_feedback.domain.report_form import KINDS
from ...field_feedback.ports import Ports
from ...field_feedback.use_cases.adopt_item import adopt_item
from ...field_feedback.use_cases.handle_report import STATUSES, dismiss, list_reports, plan, same, show
from ...items.adapters.sqlite_items import SqliteItems
from ...items.use_cases import close_parent
from .. import wiring


class _AdoptItems(SqliteItems):
    def sync_feature(self, parent_id, adopted_id):
        closed = SimpleNamespace(
            get_item=self.get_item, key_of=self.key_of,
            child_statuses=lambda pid: self.child_statuses(pid) + ["done"],
            log_event=self.log_event, update_item=self.update_item)
        close_parent.sync_feature(SimpleNamespace(items=closed), parent_id)

_FIELDS = ("key", "kind", "status", "plugin", "title", "blocked", "reason", "same_as", "former_item",
           "fixes", "created_at")
_COLS = ("key", "kind", "status", "plugin", "seen", "fixes", "title")


def _list_text(rows) -> str:
    if not rows:
        return "(no feedback)"
    cells = [[str(r["seen"] if c == "seen" else
                  (", ".join(r[c]) or "-" if c == "fixes" else r[c] or "-")) for c in _COLS]
             for r in rows]
    widths = [max(len(c.upper()), *(len(row[i]) for row in cells)) for i, c in enumerate(_COLS)]
    lines = ["  ".join(c.upper().ljust(w) for c, w in zip(_COLS, widths)).rstrip()]
    lines += ["  ".join(v.ljust(w) for v, w in zip(row, widths)).rstrip() for row in cells]
    return "\n".join(lines)


def _show_text(data) -> str:
    lines = [f"{name}: {json.dumps(data[name], ensure_ascii=False) if isinstance(data[name], list) else data[name]}"
             for name in _FIELDS]
    lines.append(f"seen: {data['seen']}")
    return "\n".join(lines) + "\n\n" + data["body"]


def _cmd_list(args, conn, root):
    data = list_reports(wiring.field_feedback_ports(conn), status=args.status, plugin=args.plugin)
    return data, _list_text(data)


def _cmd_show(args, conn, root):
    data = show(wiring.field_feedback_ports(conn), args.key)
    return data, _show_text(data)


def _cmd_plan(args, conn, root):
    status = plan(wiring.field_feedback_ports(conn), args.key, args.item)
    return {"key": args.key, "item": args.item, "status": status}, f"{args.key}: {status} in {args.item}"


def _cmd_dismiss(args, conn, root):
    dismiss(wiring.field_feedback_ports(conn), args.key, args.reason)
    return {"key": args.key, "reason": args.reason.strip()}, f"{args.key}: dismissed"


def _cmd_same(args, conn, root):
    same(wiring.field_feedback_ports(conn), args.key, args.other)
    return {"key": args.key, "same_as": args.other}, f"{args.key}: same as {args.other}"


def _cmd_adopt(args, conn, root):
    p = Ports(reports=SqliteReports(conn), items=_AdoptItems(conn))
    feedback = adopt_item(p, args.key, kind=args.kind, plugin=args.plugin)
    return {"key": args.key, "feedback": feedback}, f"{args.key} is now {feedback}"


def register(sub, common):
    feedback = sub.add_parser("feedback", help="reports of framework gaps")
    fsub = feedback.add_subparsers(dest="feedback_action", required=True)

    def command(name, run, help_text):
        p = fsub.add_parser(name, parents=[common], help=help_text)
        p.set_defaults(run=run)
        return p

    p = command("list", _cmd_list, "list feedback reports")
    p.add_argument("--status", help="|".join(STATUSES))
    p.add_argument("--plugin")
    command("show", _cmd_show, "show one feedback report").add_argument("key")
    p = command("plan", _cmd_plan, "plan a fix by hand")
    p.add_argument("key"); p.add_argument("--item", required=True)
    p = command("dismiss", _cmd_dismiss, "dismiss with a reason")
    p.add_argument("key"); p.add_argument("--reason", required=True)
    p = command("same", _cmd_same, "join a duplicate onto another report")
    p.add_argument("key"); p.add_argument("other")
    p = command("adopt", _cmd_adopt, "move an old item into feedback")
    p.add_argument("key"); p.add_argument("--kind", choices=KINDS); p.add_argument("--plugin")
