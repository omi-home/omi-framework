from pathlib import Path

from ...plans.domain.plan_parser import parse_plan
from ...plans.domain.run_steps import line as check_line
from ...plans.use_cases.board_has_items import has_items as board_has_items
from ...plans.use_cases.files_check import check as files_check
from ...plans.use_cases.import_plan import import_plan
from ...shared.adapters.sqlite.backup import backup
from .. import wiring


def _cmd_import_plan(args, conn, root):
    if board_has_items(wiring.plans_ports(conn, root)):
        backup(root)
    plan = Path(args.plan)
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


def register(sub, common, command):
    p = command("import-plan", _cmd_import_plan, "import or re-import a plan as a feature and its tasks")
    p.add_argument("plan"); p.add_argument("--repo", help="repo path the tasks belong to, e.g. sandbox/api")

    p = command("files-check", _cmd_files_check, "list tests that use a task's modified files but are not in its Files")
    p.add_argument("plan"); p.add_argument("--repo", required=True, help="repo path, e.g. sandbox/api")
