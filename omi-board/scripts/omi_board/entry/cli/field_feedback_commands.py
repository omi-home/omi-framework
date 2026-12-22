import sys
from datetime import date
from pathlib import Path

from ...field_feedback.use_cases.add_report import add_report
from ...shared.adapters.workspace_root import id_prefix
from .. import wiring
from .args import _read_text

_CACHE = "~/.claude/plugins/cache"
_CONTAINER = "/opt/omi"
_RUN = "/runs/<KEY>"


def _allowed_roots(root: Path) -> list[str]:
    """The plugin cache (as written and expanded), this framework workspace and the framework in a squad container, and a run folder with its key removed."""
    return [_CACHE, str(Path(_CACHE).expanduser()), str(Path(root).resolve()), str(root), _CONTAINER, _RUN]


def _cmd_field_feedback_add(args, conn, root):
    body = sys.stdin.read() if args.body_file == "-" else _read_text(args.body_file)
    data = add_report(wiring.field_feedback_ports(conn), id_prefix(root), kind=args.kind, title=args.title, body=body,
                      project=args.project, blocked=args.blocked, redact=args.redact,
                      allowed_roots=_allowed_roots(root), today=date.today().isoformat(), actor=args.actor)
    return data, f"{data['key']} (new)" if data["new"] else f"+1 to {data['key']}"


def register(sub, common):
    feedback = sub.add_parser("field-feedback", help="reports of framework gaps from projects, sanitized and deduped")
    fsub = feedback.add_subparsers(dest="field_feedback_action", required=True)
    p = fsub.add_parser("add", parents=[common], help="file a report, or +1 the open report of the same problem")
    p.set_defaults(run=_cmd_field_feedback_add)
    p.add_argument("--kind", required=True, help="bug|change")
    p.add_argument("--title", required=True, help="<plugin>: <short problem>")
    p.add_argument("--body-file", required=True, help="the report body; '-' reads stdin")
    p.add_argument("--project", help="the source project's name (its label project:<name>)")
    p.add_argument("--blocked", action="store_true", help="it blocked the work: priority p1")
    p.add_argument("--redact", nargs="+", action="extend", default=[], metavar="WORD", help="project words to redact")
