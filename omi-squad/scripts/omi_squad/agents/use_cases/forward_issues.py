"""Forward a run's framework-issues.md to the framework board: sent blocks are set aside, the rest stay."""
import re

from ...shared.domain.errors import SquadError
from ..domain.issue_blocks import join_blocks, split_blocks
from ..ports import Ports

NAME = "framework-issues.md"
REFUSAL = "field-feedback: too much project detail; rewrite in framework terms"


def _sent_name(p: Ports, key: str) -> str:
    n = 1
    while p.files.exists(key, f"framework-issues-sent-{n}.md"):
        n += 1
    return f"framework-issues-sent-{n}.md"


def _unkeyed(text: str, key: str) -> str:
    """`/runs/<key>` becomes `/runs/<KEY>`, only where the key ends (`OMI-1` leaves `OMI-12` alone)."""
    return re.sub(rf"/runs/{re.escape(key)}(?![A-Za-z0-9_\-])", "/runs/<KEY>", text)


def forward_issues(p: Ports, key: str) -> list[str]:
    """Send each block through `p.feedback`; returns the info lines for the run's output."""
    text = p.files.read(key, NAME)
    if not text or not text.strip():
        return []
    where = f"runs/{key}/{NAME}"
    if p.feedback is None:
        return [f"{key} framework issues kept: {where}"]
    lines, sent, kept = [], [], []
    for block in split_blocks(text):
        if not block.raw.strip():
            kept.append(block)
            continue
        try:   # a board of another version may answer oddly: that costs only this block
            if not block.title:
                raise SquadError("no `# <plugin>: <short problem>` title")
            result = p.feedback.send(block.kind, _unkeyed(block.title, key), _unkeyed(block.body, key))
            if not isinstance(result, dict) or "key" not in result or "new" not in result:
                raise SquadError("unexpected answer from the framework board")
            line = f"{key} reported to omi-framework: " + \
                (f"{result['key']} (new)" if result["new"] else f"(+1 to {result['key']})")
        except Exception as exc:
            kept.append(block)
            lines.append(f"{key} framework issue refused (too much project detail): {where}" if REFUSAL in str(exc)
                         else f"{key} framework issue not sent ({exc}): {where}")
            continue
        sent.append(block)
        lines.append(line)
    if sent:
        p.files.write(key, _sent_name(p, key), join_blocks(sent))
        rest = join_blocks(kept)
        if rest.strip():
            p.files.write(key, NAME, rest)
        else:
            p.files.remove(key, NAME)
    return lines
