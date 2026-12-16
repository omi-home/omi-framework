from ...milestones.use_cases import add_milestone as add_milestone_case, close_milestone as close_milestone_case, list_milestones as list_milestones_case
from ...shared.adapters.sqlite.backup import backup
from ...shared.domain.errors import BoardError
from .. import wiring
from .args import _port
from .output import _milestone_text


def _cmd_backup(args, conn, root):
    path = backup(root)
    return {"path": path.as_posix()}, path.as_posix()


def _cmd_milestone(args, conn, root):
    if args.action != "list" and not args.name:
        raise BoardError(f"milestone {args.action} needs a name")
    if args.action == "add":
        data = add_milestone_case.add_milestone(wiring.milestones_ports(conn), args.name, args.due)
    elif args.action == "close":
        data = close_milestone_case.close_milestone(wiring.milestones_ports(conn), args.name)
    else:
        data = list_milestones_case.list_milestones(wiring.milestones_ports(conn))
        return data, "\n".join(_milestone_text(m) for m in data) or "(no milestones)"
    return data, _milestone_text(data)


def register(sub, common, command):
    command("backup", _cmd_backup, "copy board.db into .omi/board/backups/")

    p = command("web", None, "serve a read-only live view of the board at 127.0.0.1 until Ctrl+C")
    p.add_argument("--port", type=_port, default=8765); p.add_argument("--no-open", action="store_true")


def register_milestone(sub, common, command):
    p = command("milestone", _cmd_milestone, "milestone add|list|close")
    p.add_argument("action", choices=("add", "list", "close")); p.add_argument("name", nargs="?")
    p.add_argument("--due", help="YYYY-MM-DD")
