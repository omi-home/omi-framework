"""What to add to a quota stop's detail when a profile is inside its off hours."""


def run_anyway(detail: str, role: str, key: str) -> str:
    """The command (or edit) that lets a profile in its off hours run now, else "".

    `detail` is the board's quota message without its `quota:` prefix: `no <role> profile of level
    <level> can run; <name>: <why>; ...`.
    """
    for entry in detail.split("; ")[1:]:
        name, sep, why = entry.partition(": ")
        if sep and why.startswith("off hours until "):
            quoted = f'"{name}"' if " " in name else name
            if role == "engineer":
                return f"; run it now anyway: run {key} --profile {quoted}"
            return f"; to use it now: squad-config profile edit {quoted} --off-hours none"
    return ""
