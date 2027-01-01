import re
from pathlib import Path

from ...plans.domain.plan_parser import parse_plan
from ...plans.domain.run_steps import line as check_line
from ...plans.domain.task_size import size_warnings
from ...plans.use_cases.board_has_items import has_items as board_has_items
from ...plans.use_cases.files_check import check as files_check
from ...plans.use_cases.files_check import fix as files_fix
from ...plans.use_cases.import_plan import import_plan
from ...shared.adapters.sqlite.backup import backup
from ...shared.adapters.sqlite.connection import open_board
from ...shared.domain.errors import BoardError
from ...shared.domain.task_number import parse
from .. import wiring


def _cmd_import_plan(args, conn, root):
    if board_has_items(wiring.plans_ports(conn, root)):
        backup(root)
    plan = Path(args.plan)
    path = plan if plan.is_absolute() else root / plan
    data = import_plan(wiring.plans_ports(conn, root), path, repo=args.repo, actor=args.actor)
    text = (f"feature {data['feature']}; created {', '.join(data['created']) or '-'}; "
            f"updated {', '.join(data['updated']) or '-'}")
    if data["missing"]:
        text += f"; in the board but not in the plan: Task {', Task '.join(map(str, data['missing']))}"
    repo, tasks = data.pop("repo"), data.pop("tasks")
    ports = wiring.plans_ports(conn, root, root / repo)
    plan_rel = ports.files.relative(path)
    closed = ports.plans.closed_tasks(plan_rel)
    found = files_check(ports, {"tasks": tasks})
    data["warnings"] = [check_line(f) for f in found if f["task"] not in closed]
    data["closed_warnings"] = sum(1 for f in found if f["task"] in closed)
    for warning in data["warnings"]:
        text += f"\nwarning: {warning}"
    if data["closed_warnings"]:
        text += f"\n{data['closed_warnings']} warning(s) of done or cancelled tasks not shown"
    return data, text


def _task_number(value: str) -> int | str:
    try:
        return parse(value)
    except BoardError:
        raise BoardError(f"--task '{value}' must be N or N.M") from None


def _task_range(value: str) -> set[int | str]:
    bad = f"--tasks '{value}' must be N, N.M or N-M"
    m = re.fullmatch(r"(\d+(?:\.\d+)*)(?:-(\d+(?:\.\d+)*))?", value)
    if not m:
        raise BoardError(bad)
    try:
        first = parse(m.group(1))
        last = parse(m.group(2)) if m.group(2) is not None else None
    except BoardError:
        raise BoardError(bad) from None
    if last is None:
        return {first}
    if not isinstance(first, int) or not isinstance(last, int) or last < first:
        raise BoardError(bad)
    return set(range(first, last + 1))


def _with_warnings(text: str, warnings: list[str]) -> str:
    return "\n".join([text] + [f"warning: {w}" for w in warnings])


def _limited_warnings(parsed: dict, tasks: set[int | str] | None) -> list[str]:
    return [w for w in size_warnings(parsed)
            if tasks is None or any(w.startswith(f"Task {n}:") for n in tasks)]


def _cmd_files_check(args, conn, root):
    plan = Path(args.plan)
    path = plan if plan.is_absolute() else root / plan
    ports = wiring.plans_ports(conn, root, root / args.repo)
    text = ports.files.read_plan(path)
    parsed = parse_plan(text, args.plan)
    tasks = _task_range(args.tasks) if args.tasks else None
    warnings = _limited_warnings(parsed, {args.task} if args.task is not None else tasks)
    if not args.fix:
        found = files_check(ports, parsed, task=args.task)
        base = "\n".join(check_line(f) for f in found) or "(no missing tests)"
        return {"missing": found, "warnings": warnings}, _with_warnings(base, warnings)
    if conn is None and tasks is None:
        conn = open_board(root)
        try:
            ports = wiring.plans_ports(conn, root, root / args.repo)
            fixed, added = files_fix(ports, path, text, parsed, tasks)
        finally:
            conn.close()
    else:
        fixed, added = files_fix(ports, path, text, parsed, tasks)
    if fixed != text:
        path.write_text(fixed, encoding="utf-8")
    base = "\n".join(added) or "(nothing added)"
    return {"added": added, "warnings": warnings}, _with_warnings(base, warnings)


def register(sub, common, command):
    p = command("import-plan", _cmd_import_plan, "import or re-import a plan as a feature and its tasks")
    p.add_argument("plan"); p.add_argument("--repo", help="repo path the tasks belong to, e.g. sandbox/api")

    p = command("files-check", _cmd_files_check, "list what a plan misses: tests, importers and callers of a changed module, wrong paths, step-files, whole-folder or serial Run steps (--json: {\"missing\": [{task, test|kind|step, ..., line}], \"warnings\": [text]})")
    p.add_argument("plan"); p.add_argument("--repo", required=True, help="repo path, e.g. sandbox/api")
    p.add_argument("--task", type=_task_number, help="check only this task")
    p.add_argument("--fix", action="store_true", help="add each flagged test to its task's Files in the plan")
    p.add_argument("--tasks", help="with --fix: task number or range, e.g. 10-11 (default: every task not done or cancelled)")
