"""Sync one repo: fast-forward the host repo's develop from the hub."""
from ...shared.domain.squad import Squad
from ..ports import Ports


def sync(p: Ports, sq: Squad, repo: str) -> str:
    return p.repos.sync(repo)
