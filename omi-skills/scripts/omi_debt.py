"""Shortcut ledger: every `shortcut: <ceiling>, <upgrade>` comment, grouped by file.

python omi_debt.py [--root DIR] [--marker WORD] [--blame] [--json] [--out FILE] [folder]

Skips what .gitignore ignores (via `git grep --no-index --exclude-standard`; without git,
a plain walk that skips dependency and build folders). Markdown is skipped: it documents
the convention, it does not carry debt.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from omi_skills.shared.adapters.file_walk import IGNORED_DIRS  # noqa: E402

COMMENT = r"(#|//|/[*]|--|<!--)"  # also valid as a git grep -E (POSIX ERE) pattern
CLOSERS = re.compile(r"\s*(?:\*/|-->)\s*$")
# git grep honours .gitignore; these are skipped even when not ignored (dependencies, not code).
DEPENDENCY_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__"}
MAX_BYTES = 2_000_000  # fallback walk: skip files this big (bundles, data)


def _pattern(marker: str) -> re.Pattern:
    # The comment marker must start the line or follow a space: "--shortcut:" inside a string is not one.
    return re.compile(r"(?:^|\s)" + COMMENT + r" ?" + re.escape(marker) + r":\s*(?P<body>.*)", re.I)


def _git_hits(root: Path, folder: str, marker: str) -> list[tuple[str, int, str]] | None:
    """None when git is missing or fails."""
    regex = "(^|[[:space:]])" + COMMENT + " ?" + re.escape(marker) + ":"
    try:
        # -z and quotePath=false: paths come back raw (non-ASCII, colons) instead of C-quoted.
        run = subprocess.run(
            ["git", "-c", "core.quotePath=false", "grep", "--no-index", "--exclude-standard",
             "-z", "-n", "-I", "-i", "-E", regex, "--", folder or "."],
            cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    if run.returncode not in (0, 1):  # 1 = no match
        return None
    hits = []
    for line in run.stdout.splitlines():
        parts = line.split("\0", 2)
        if len(parts) == 3 and parts[1].isdigit():
            hits.append((parts[0].replace("\\", "/"), int(parts[1]), parts[2]))
    return hits


def _walk_hits(root: Path, folder: str, pat: re.Pattern) -> list[tuple[str, int, str]]:
    hits = []
    for dirpath, dirs, files in os.walk(root / folder if folder else root):
        # Without git there is no .gitignore: skip build output and hidden folders too.
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS and not d.startswith(".")]
        for f in files:
            path = Path(dirpath) / f
            try:
                if path.stat().st_size > MAX_BYTES:
                    continue
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            rel = path.relative_to(root).as_posix()
            for n, line in enumerate(text.splitlines(), 1):
                if pat.search(line):
                    hits.append((rel, n, line))
    return hits


def _blame(root: Path, path: str, line: int) -> str:
    try:
        run = subprocess.run(["git", "blame", "--porcelain", f"-L{line},{line}", "--", path],
                             cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r"(?m)^author (.*)$", run.stdout)
    return m.group(1) if m else ""


def ledger(root: Path, folder: str = "", marker: str = "shortcut", blame: bool = False) -> list[dict]:
    pat = _pattern(marker)
    hits = _git_hits(root, folder, marker)
    if hits is None:
        hits = _walk_hits(root, folder, pat)
    rows = []
    for path, line, text in sorted(hits):
        if path.lower().endswith((".md", ".markdown")) or set(path.split("/")) & DEPENDENCY_DIRS:
            continue
        m = pat.search(text)
        if not m:
            continue
        body = CLOSERS.sub("", m.group("body")).strip()
        # `shortcut: <ceiling>, <upgrade>`; a semicolon is accepted as the separator too.
        ceiling, upgrade = (re.split(r"[,;]", body, maxsplit=1) + [""])[:2]
        ceiling, upgrade = ceiling.strip().rstrip("."), upgrade.strip().rstrip(".")
        row = {"path": path, "line": line, "ceiling": ceiling, "upgrade": upgrade, "no_trigger": not upgrade}
        if blame:
            row["owner"] = _blame(root, path, line)
        rows.append(row)
    return rows


def render(rows: list[dict]) -> str:
    if not rows:
        return "No shortcut debt. Clean ledger."
    out, current = [], None
    for r in rows:
        if r["path"] != current:
            current = r["path"]
            out.append(current)
        upgrade = f" upgrade: {r['upgrade']}." if r["upgrade"] else ""
        owner = f" owner: {r['owner']}." if r.get("owner") else ""
        tag = " [no-trigger]" if r["no_trigger"] else ""
        out.append(f"  {r['line']}: ceiling: {r['ceiling']}.{upgrade}{owner}{tag}")
    missing = sum(r["no_trigger"] for r in rows)
    out.append(f"{len(rows)} markers, {missing} with no trigger.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omi-debt", description="List shortcut: comments as a debt ledger.")
    p.add_argument("folder", nargs="?", default="", help="limit to this folder, relative to --root")
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--marker", default="shortcut", help="marker word (default: shortcut)")
    p.add_argument("--blame", action="store_true", help="add the author of each line (git projects)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", help="also write the ledger to this file")
    args = p.parse_args(argv)
    root = Path(args.root)
    folder = args.folder.replace("\\", "/").strip("/")
    if not (root / folder).is_dir():
        print(f"omi-debt: no folder '{folder or root}'", file=sys.stderr)
        return 2
    rows = ledger(root, folder, args.marker, args.blame)
    text = json.dumps(rows, ensure_ascii=False) if args.json else render(rows)
    print(text)
    if args.out:
        (root / args.out).write_text(text + "\n", encoding="utf-8")
        print(f"omi-debt: wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
