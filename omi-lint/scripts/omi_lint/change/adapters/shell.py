"""Run a project's command in a folder of the workspace."""
import subprocess
from pathlib import Path


class LocalShell:
    def __init__(self, root: Path):
        self.root = Path(root)

    def run(self, command: str, cwd: str) -> int:
        # fd 2 for stdout: whatever the command prints must not break `--json` on stdout.
        return subprocess.run(command, shell=True, cwd=self.root / cwd, stdin=subprocess.DEVNULL,
                              stdout=2).returncode
