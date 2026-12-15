"""setup: main's role file and skill deny list."""
from ...shared.domain.squad import Squad
from ..domain.status_text import MAIN_DENY
from ..ports import Ports


def setup(p: Ports, sq: Squad) -> list[str]:
    """Idempotent; never overwrites a role file. Squad settings live on omi-board (`squad-config`), so it never adds
    a `squad` section to omi-setting.json. Returns what changed."""
    changed = []
    if p.omi_setup.ensure_role_file():
        changed.append(".claude/AGENTS.md created")
    deny = p.omi_setup.denied()
    missing = [s for s in MAIN_DENY if f"Skill({s})" not in deny]
    if missing:
        p.omi_setup.apply_isolation(missing)
        changed += [f"permissions.deny += Skill({s})" for s in missing]
    return changed
