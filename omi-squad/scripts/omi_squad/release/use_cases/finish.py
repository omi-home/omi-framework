"""release finish: after the user merged the release PR on GitHub, tag main, sync develop, close the milestones."""
import json

from .start import _removes_release_group
from ..ports import Ports
from ...shared.domain.errors import SquadError
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad


@_removes_release_group
def finish(p: Ports, sq: Squad, repo: str) -> dict:
    data = p.files.pending(repo)
    if data is None:
        raise SquadError(f"{repo}: no release in progress")
    host, base = sq.root / repo, sq.base_branch
    units = data.get("units")
    tags = [u["tag"] for u in units] if units else [data["version"]]
    milestones = [f"{u['name']} {u['version']}" for u in units] if units else [data["version"]]
    state = json.loads(p.git.gh(host, "pr", "view", str(data["pr"]), "--json", "state"))["state"]
    if state != "MERGED":
        raise SquadError(f"{repo}: release PR #{data['pr']} is not merged yet")
    p.git.run(host, "fetch", "-q", "origin")
    for tag in tags:
        if not p.git.run(host, "rev-parse", "-q", "--verify", f"refs/tags/{tag}", check=False):
            p.git.run(host, "tag", tag, "origin/main")   # a re-run after a stop below keeps the first tag
    p.git.run(host, "push", "-q", "origin", *tags)
    if p.git.run(host, "branch", "--show-current") != base:
        raise SquadError(f"{repo}: tagged {', '.join(tags)}; check out '{base}' and run finish again to sync it")
    if not p.git.fast_forward(host, "origin/main"):
        p.git.run(host, "merge", "-q", "--no-edit", "origin/main")
    p.git.run(host, "push", "-q", "origin", base)
    p.git.run(host, "push", "-q", str(hub_path(sq, repo)), f"{base}:{base}")
    for milestone in milestones:
        p.board.call("milestone", "close", milestone)
    p.files.remove_pending(repo)
    if units:
        return {"units": units}
    return {"version": data["version"], "tag": data["version"]}
