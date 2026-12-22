"""When two reports are the same problem: same plugin, same command or skill, same title words."""
import re

from .report_form import section

_STOP = frozenset("a an the is are was were be been of to in on at for with by from and or not no it its as "
                  "when then that this does do did after before but into than redacted".split())


def signature(title: str, body: str) -> tuple[str, str, tuple[str, ...]]:
    plugin, _, rest = title.partition(":")
    command = re.search(r"`([^`]+)`", section(body, "Framework") or "")
    words = {w for w in re.findall(r"[a-z0-9]+", rest.lower()) if w not in _STOP}
    return plugin.strip().lower(), command.group(1).strip() if command else "", tuple(sorted(words))
