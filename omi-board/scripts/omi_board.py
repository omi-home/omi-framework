"""Entry point: python omi_board.py --root <workspace> <command> [--json]."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from omi_board.entry.cli import main as cli  # noqa: E402

if __name__ == "__main__":
    # The JSON contract is UTF-8: a piped stdout on Windows would otherwise be cp1252 and fail on "→" or Vietnamese.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(cli.main())
