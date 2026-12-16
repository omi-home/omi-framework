import re
import sys
from pathlib import Path

from ...findings.domain.quick_format import parse_quick
from ...findings.use_cases.add_finding import add_finding
from ...findings.use_cases.lifecycle import dismiss, plan, release, resolve
from ...findings.use_cases.list_findings import list_findings, show
from ...findings.use_cases.match import match
from ...shared.domain.errors import BoardError
from .. import wiring
from .output import _findings_out, _keys_out, _show_text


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
    return _keys_out([add_finding(wiring.findings_ports(conn), item=args.item, repo=args.repo, actor=args.actor, **f) for f in parsed])


def _cmd_finding_list(args, conn, root):
    return _findings_out(list_findings(wiring.findings_ports(conn), status=args.status, repo=args.repo, file=args.file, item=args.item))


def _cmd_finding_show(args, conn, root):
    data = show(wiring.findings_ports(conn), args.key)
    return data, _show_text(data)


def _cmd_finding_match(args, conn, root):
    return _findings_out(match(wiring.findings_ports(conn), args.key))


def _cmd_finding_plan(args, conn, root):
    return _keys_out(plan(wiring.findings_ports(conn), args.keys, args.item, args.actor))


def _cmd_finding_release(args, conn, root):
    if args.outside is not None and args.item is not None:
        raise BoardError("finding release --outside takes finding keys")
    if bool(args.keys) == bool(args.item):
        raise BoardError("finding release takes either finding keys or --item")
    return _keys_out(release(wiring.findings_ports(conn), findings=args.keys, item=args.item, actor=args.actor,
                             outside=args.outside))


def _cmd_finding_resolve(args, conn, root):
    return _keys_out(resolve(wiring.findings_ports(conn), args.item, args.actor))


def _cmd_finding_dismiss(args, conn, root):
    dismiss(wiring.findings_ports(conn), args.key, args.reason, args.actor)
    return {"key": args.key}, f"{args.key}: dismissed"


def register(sub, common):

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
