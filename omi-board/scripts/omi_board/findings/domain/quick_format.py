import re

from omi_board.shared.domain.errors import BoardError

SEVERITIES = ("bug", "risk", "nit", "q")
_QUICK = re.compile(r"^[-*]?\s*`?(?:(?P<file>[^\s:`]+):)?L(?P<a>\d+)(?:-L?(?P<b>\d+))?(?P<more>(?:,\s*L\d+(?:-L?\d+)?)*): "
                    r"(?:🔴 |🟡 |🔵 |❓ )?(?P<sev>bug|risk|nit|q): (?P<text>.+?)`?$")


def parse_quick(text: str, default_file: str | None) -> list[dict]:
    found = []
    for line in text.splitlines():
        m = _QUICK.match(line.strip())
        if not m:
            continue
        file = m.group("file") or default_file
        if not file:
            raise BoardError(f"no file in '{line.strip()}': pass --file")
        more = [place.strip() for place in m.group("more").split(",") if place.strip()]
        body = m.group("text").strip() + (f" (also {', '.join(more)})" if more else "")
        found.append({"file": file, "line_start": int(m.group("a")), "line_end": int(m.group("b")) if m.group("b") else None,
                      "severity": m.group("sev"), "text": body})
    return found
