"""Review commands: review-plan, quality-control. Each handler gets (args, root) and returns (json data, text,
exit code)."""
from pathlib import Path

from .. import wiring
from ...pipeline.use_cases import run as run_use
from ...quality.use_cases.accept import accept as quality_accept
from ...quality.use_cases.quality_control import run as quality_run
from ...shared.adapters import settings_file
from ...shared.adapters.board_client import BoardClient
from ...shared.domain.errors import SquadError
from .output import _stops_out


def _cmd_quality_control(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    if args.first == "accept":
        if not args.repo:
            raise SquadError("quality-control accept needs the repo path")
        if not args.reason:
            raise SquadError("quality-control accept needs --reason TEXT")
        data = quality_accept(wiring.quality_ports(sq, board), sq, args.repo, args.criterion or None, args.reason)
        accepted = ", ".join(data["accepted"]) or "(none)"
        return data, f"quality-control {args.repo} accepted: {accepted} ({args.reason})", 0
    if args.repo or args.rest:
        raise SquadError("usage: quality-control <repo> | "
                         "quality-control accept <repo> [--criterion ID ...] --reason TEXT")
    stop = quality_run(wiring.quality_ports(sq, board), sq, args.first)
    data, _, code = _stops_out([stop])
    line = f"quality-control {args.first} {stop.kind}" + (f": {stop.detail}" if stop.detail else "")
    return data, line, code


def _cmd_review_plan(args, root):
    sq = settings_file.load(root)
    data, text, code = _stops_out(run_use.run_plan_review(wiring.pipeline_ports(sq, BoardClient(root)), sq,
                                                          Path(args.plan).as_posix()))
    return data, text if data else "no blocking findings (nits, if any, are findings on the board)", code
