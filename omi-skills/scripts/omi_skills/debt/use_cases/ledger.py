"""The shortcut ledger of a folder."""
from pathlib import PurePath

from omi_skills.debt.domain.markers import pattern, row
from omi_skills.debt.ports import Blame, Hits


def ledger(root: PurePath, git: Hits, walk: Hits, blame: Blame, folder: str = "", marker: str = "shortcut",
           with_blame: bool = False) -> list[dict]:
    pat = pattern(marker)
    hits = git.hits(root, folder, marker)
    if hits is None:
        hits = walk.hits(root, folder, marker)
    rows = []
    for path, line, text in sorted(hits):
        r = row(path, line, text, pat)
        if r is None:
            continue
        if with_blame:
            r["owner"] = blame.blame(root, path, line)
        rows.append(r)
    return rows
