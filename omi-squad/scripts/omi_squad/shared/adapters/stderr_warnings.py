"""Warnings for the user, on stderr: stdout carries `--json`."""
import sys


class StderrWarnings:
    def warn(self, text: str) -> None:
        print(f"omi-squad: {text}", file=sys.stderr)
