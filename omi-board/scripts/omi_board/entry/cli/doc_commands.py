from ...documents.adapters.doc_files import DocFiles
from ...documents.use_cases.approve import approve as approve_doc
from ...documents.use_cases.diff import diff as diff_doc
from ...documents.use_cases.show_docs import get_doc, list_docs, version_content
from ...documents.use_cases.supersede import supersede as supersede_doc
from ...documents.use_cases.sync import sync as sync_doc
from ...plans.domain.plan_parser import parse_plan
from ...plans.domain.run_steps import line as check_line
from ...plans.use_cases.files_check import check as files_check
from ...shared.domain.errors import BoardError
from .. import wiring


def _cmd_doc_sync(args, conn, root):
    data = sync_doc(wiring.documents_ports(conn, root), actor=args.actor)
    return data, "; ".join(f"{k} {', '.join(v) or '-'}" for k, v in data.items())


def _cmd_doc_list(args, conn, root):
    rows = list_docs(wiring.documents_ports(conn, root), kind=args.kind, status=args.status)
    if not rows:
        return rows, "(no documents)"
    cells = [[r["kind"], r["status"], "missing" if r["missing"] else "yes" if r["changed_since_approval"] else "-",
              str(r["latest"]), r["path"], r["title"]] for r in rows]
    head = ["KIND", "STATUS", "CHANGED", "VERSIONS", "PATH", "TITLE"]
    widths = [max(len(h), *(len(c[i]) for c in cells)) for i, h in enumerate(head)]
    return rows, "\n".join("  ".join(v.ljust(w) for v, w in zip(line, widths)).rstrip() for line in [head, *cells])


def _cmd_doc_show(args, conn, root):
    data = get_doc(wiring.documents_ports(conn, root), args.ref)
    if args.version:
        data["version"] = args.version
        data["content"] = version_content(wiring.documents_ports(conn, root), args.ref, args.version)
    return data, data["content"].rstrip("\n")


def _cmd_doc_diff(args, conn, root):
    text = diff_doc(wiring.documents_ports(conn, root), args.ref, args.from_n, args.to_n)
    return {"diff": text}, text.rstrip("\n") or "(no changes)"


def _cmd_doc_approve(args, conn, root):
    warning = ""
    closed_tasks = {}
    snap = DocFiles(root).snapshot(args.path)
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
    data = approve_doc(wiring.documents_ports(conn, root), args.path, by=args.by, actor=args.actor)
    return data, f"{data['path']}: approved v{data['approved_number']} by {args.by}{warning}"


def _cmd_doc_supersede(args, conn, root):
    data = supersede_doc(wiring.documents_ports(conn, root), args.old, args.by, args.actor)
    return data, f"{data['path']}: superseded by {data['superseded_by']}"


def register(sub, common):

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
