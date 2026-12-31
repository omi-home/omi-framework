"""Plan commands: status, init, next, sync. Each handler gets (args, root) and returns (json data, text)."""
from pathlib import Path

from .. import wiring
from ...plan.use_cases.init import init as plan_init
from ...plan.use_cases.next_tasks import next_tasks as plan_next_tasks
from ...plan.use_cases.sync import sync as plan_sync
from ...shared.adapters import settings_file
from ...shared.adapters.board_client import BoardClient
from ...workspace.domain.status_text import status_text
from ...workspace.use_cases.status import status as workspace_status


def _cmd_status(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    data = workspace_status(wiring.workspace_ports(sq, board), sq)
    return data, status_text(data)


def _cmd_init(args, root):
    board = BoardClient(root)
    sq = settings_file.load(root)
    data = plan_init(wiring.plan_ports(sq, board), sq, Path(args.plan).as_posix())
    lines = [f"repos {', '.join(data['repos'])}; ready {', '.join(data['ready']) or '-'}"]
    lines += [f"warning: {text}" for text in data["warnings"]]
    lines += [f"synced {repo}" for repo in data.get("synced", {})]
    lines += [f"not synced {repo}: {reason}" for repo, reason in data.get("not_synced", {}).items()]
    return data, "\n".join(lines)


def _cmd_next(args, root):
    sq = settings_file.load(root)
    data = plan_next_tasks(wiring.plan_ports(sq, BoardClient(root)), sq, args.plan)
    return data, "\n".join(f"{t['key']}  {t['level']}  {t['title']}" for t in data) or "(nothing ready)"


def _cmd_sync(args, root):
    sq = settings_file.load(root)
    p = wiring.plan_ports(sq, BoardClient(root))
    data = {repo: plan_sync(p, sq, repo) for repo in ([args.repo] if args.repo else p.repos.repos())}
    return data, "\n".join(f"{repo} develop at {sha[:10]}" for repo, sha in data.items())
