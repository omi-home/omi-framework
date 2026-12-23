"""What changed on the host's Docker between two snapshots of its containers, volumes and images."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Resource:
    name: str
    mine: bool   # it carries this workspace's own label


def changes(before: dict[str, dict[str, Resource]], after: dict[str, dict[str, Resource]]) -> list[str]:
    """`new <kind> <name>` and `gone <kind> <name>`, sorted; both arguments map kind -> id -> resource. Concurrent
    squad runs make resources of this workspace and replace its images, so those are left out. A squad task that
    merges meanwhile removes its own group, so a gone container or volume of this workspace is marked."""
    lines = []
    for kind in before.keys() | after.keys():
        old, new = before.get(kind, {}), after.get(kind, {})
        lines += [f"new {kind} {new[i].name}" for i in new.keys() - old.keys() if not new[i].mine]
        lines += [f"gone {kind} {old[i].name}" + (" (this workspace's own)" if old[i].mine else "")
                  for i in old.keys() - new.keys()
                  if not (kind == "image" and old[i].mine)]
    return sorted(lines)
