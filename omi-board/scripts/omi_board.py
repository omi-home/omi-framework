"""Entry point: python omi_board.py --root <workspace> <command> [--json]."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from omi_board import cli  # noqa: E402

if __name__ == "__main__":
    sys.exit(cli.main())
