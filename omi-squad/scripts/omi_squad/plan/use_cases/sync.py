"""Sync one repo: fast-forward the host repo's develop from the hub."""
from ...shared.domain.errors import DirtyHost, SquadError
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad
from ..ports import Ports


def sync(p: Ports, sq: Squad, repo: str) -> str:
    host, hub, base = sq.root / repo, hub_path(sq, repo), sq.base_branch
    if p.git.run(host, "status", "--porcelain", "--untracked-files=no", check=False):
        raise DirtyHost(f"{repo}: uncommitted changes; commit or stash them first")
    current = p.git.run(host, "branch", "--show-current")
    try:
        if current == base:
            p.git.run(host, "pull", "-q", "--ff-only", str(hub), base)
        else:
            p.git.run(host, "fetch", "-q", str(hub), f"refs/heads/{base}:refs/heads/{base}")
    except SquadError as exc:
        detail = str(exc).removeprefix("git pull: ")
        detail = detail.removeprefix("git fetch: ")
        raise SquadError(f"{repo}: cannot fast-forward host {base} from the hub ({detail}); "
                         f"do not edit {base} by hand while the squad runs") from None
    return p.git.run(host, "rev-parse", base)
