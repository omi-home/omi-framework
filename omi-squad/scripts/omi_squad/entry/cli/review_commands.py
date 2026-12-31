"""Review commands: review-draft, review-plan, quality-control. Each handler gets (args, root) and returns
(json data, text, exit code)."""
from pathlib import Path

from .. import wiring
from ...pipeline.use_cases import run as run_use
from ...plan.use_cases import review_draft as review_draft_use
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


def _cmd_review_draft(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    answers = None
    if args.answers is not None:
        source = Path(args.answers)
        source = source if source.is_absolute() or source.exists() else root / source
        if not source.is_file():
            raise SquadError(f"{args.answers}: no such file")
        answers = source.read_text(encoding="utf-8")
    plan_rel = Path(args.plan).as_posix()
    if not (root / plan_rel).is_file():
        raise SquadError(f"{args.plan}: no such plan file")
    stop, warnings = review_draft_use.review_draft(wiring.plan_ports(sq, board), sq, plan_rel, args.repo,
                                                   answers=answers)
    data = {"key": stop.key, "kind": stop.kind, "detail": stop.detail, "warnings": warnings}
    lines = [f"warning: {w}" for w in warnings]
    lines.append(f"{stop.key} {stop.kind}" + (f": {stop.detail}" if stop.detail else ""))
    code = 0 if stop.kind in ("clean", "reviewed") else 3 if stop.kind == "infra" else 10
    return data, "\n".join(lines), code


def _cmd_review_plan(args, root):
    sq = settings_file.load(root)
    data, text, code = _stops_out(run_use.run_plan_review(wiring.pipeline_ports(sq, BoardClient(root)), sq,
                                                          Path(args.plan).as_posix()))
    return data, text if data else "no blocking findings (nits, if any, are findings on the board)", code
