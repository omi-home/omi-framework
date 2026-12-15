"""Release commands: release <repo> and release finish <repo>. The handler gets (args, root) and returns
(json data, text)."""
from .. import wiring
from ...release.use_cases.finish import finish as release_finish
from ...release.use_cases.start import start as release_start
from ...shared.adapters import settings_file
from ...shared.adapters.board_client import BoardClient
from ...shared.domain.errors import SquadError


def _units(data: dict) -> str:
    return ", ".join(f"{u['name']} {u['version']}" for u in data["units"])


def _cmd_release(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    if args.first == "finish":
        if not args.repo:
            raise SquadError("release finish needs the repo path, e.g. sandbox/api")
        data = release_finish(wiring.release_ports(sq, board), sq, args.repo)
        if "units" in data:
            return data, f"{args.repo}: {_units(data)}: tagged on main, develop synced, milestones closed"
        return data, f"{args.repo} {data['version']}: tagged on main, develop synced, milestone closed"
    if args.repo:
        raise SquadError("usage: release <repo> | release finish <repo>")
    data = release_start(wiring.release_ports(sq, board), sq, args.first)
    if "units" in data:
        return data, (f"{args.first}: {_units(data)}: PR #{data['pr']} open; merge it on GitHub, then "
                      f"'omi_squad.py release finish {args.first}'")
    return data, (f"{args.first} {data['version']}: PR #{data['pr']} open; merge it on GitHub, then "
                  f"'omi_squad.py release finish {args.first}'")
