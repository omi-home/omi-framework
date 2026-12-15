"""Entry point: python omi_squad.py --root <workspace> <command> [--json]."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from omi_squad.entry.cli import main  # noqa: E402

if __name__ == "__main__":
    # Piped stdout on Windows is cp1252; board text and the Docker-down message are UTF-8.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main.main())
