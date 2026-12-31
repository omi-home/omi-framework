import sys

from ...documents.use_cases.plan_review import answer as answer_plan, record as record_plan, show as show_plan
from ...findings.domain.quick_format import parse_quick
from .. import wiring
from .args import _read_text


def _read_source(path: str) -> str:
    return sys.stdin.read() if path == "-" else _read_text(path)


def _cmd_review_add(args, conn, root):
    data = record_plan(wiring.documents_ports(conn, root), args.plan, version=args.version, round=args.round,
                       findings=parse_quick(_read_source(args.source), args.plan))
    text = (f"{args.plan}: round {data['round']} review of v{data['version']} recorded"
            f" ({len(data['findings'])} findings)")
    return data, text


def _cmd_review_answer(args, conn, root):
    data = answer_plan(wiring.documents_ports(conn, root), args.plan, _read_source(args.source))
    return data, f"{args.plan}: {len(data['findings'])} findings answered"


def _cmd_review_show(args, conn, root):
    data = show_plan(wiring.documents_ports(conn, root), args.plan)
    lines = [f"{data['path']}: {data['state']} (next: {data['next']})"]
    for f in data["findings"]:
        task = f" [Task {f['task_number']}]" if f["task_number"] is not None else ""
        given = f" ({f['answer']})" if f["answer"] else ""
        lines.append(f"{f['number']}. {data['path']}:L{f['line_start']}{task} {f['severity']}: {f['text']}{given}")
    return data, "\n".join(lines)


def register(dsub, common):
    def review_command(name, run, help_text):
        p = dsub.add_parser(name, parents=[common], help=help_text)
        p.set_defaults(run=run)
        return p

    p = review_command("review-add", _cmd_review_add, "record the review of one version of a plan")
    p.add_argument("plan"); p.add_argument("--version", type=int, required=True)
    p.add_argument("--round", type=int, choices=(1, 2), required=True)
    p.add_argument("--from", dest="source", required=True, help="quick findings file; '-' reads stdin")
    p = review_command("review-answer", _cmd_review_answer, "answer every finding of the latest review")
    p.add_argument("plan"); p.add_argument("--from", dest="source", required=True, help="answers file; '-' reads stdin")
    review_command("review-show", _cmd_review_show, "show a plan's review and what it still needs").add_argument("plan")
