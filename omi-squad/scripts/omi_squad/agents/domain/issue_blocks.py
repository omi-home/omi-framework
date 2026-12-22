"""The blocks of a run's framework-issues.md: one `# <plugin>: <short problem>` report each."""
import re
from dataclasses import dataclass

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


@dataclass(frozen=True)
class Block:
    kind: str    # bug | change (a `# gap: ...` title)
    title: str   # "" for the text before the first title
    body: str    # the text after the title line
    raw: str     # the block as written


def _block(lines: list[str]) -> Block:
    raw = "".join(lines)
    if not lines[0].startswith("# "):
        return Block("bug", "", raw, raw)
    title = lines[0][2:].strip()
    kind = "change" if title.startswith("gap:") else "bug"
    return Block(kind, title.removeprefix("gap:").strip(), "".join(lines[1:]), raw)


def split_blocks(text: str) -> list[Block]:
    """A block starts at a line beginning `# ` outside a code fence; text before the first one is a block too."""
    groups: list[list[str]] = []
    fence = None
    for line in text.splitlines(keepends=True):
        if fence is None and line.startswith("# ") or not groups:
            groups.append([])
        groups[-1].append(line)
        m = _FENCE.match(line)
        if m and (fence is None or m.group(1).startswith(fence)):
            fence = m.group(1) if fence is None else None
    return [_block(g) for g in groups]


def join_blocks(blocks: list[Block]) -> str:
    return "".join(b.raw for b in blocks)
