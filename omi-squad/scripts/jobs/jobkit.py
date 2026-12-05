"""Shared by the in-container jobs: run git, print one JSON object, turn failures into {"error": ...} exit 1.

Stdlib only and no import from omi_squad: these files are copied alone into the image (/opt/omi/jobs).
"""
import json
import subprocess
import sys


class JobError(Exception):
    pass


def git(repo, *args, check=True, env=None) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
                            errors="replace", env=env)
    if check and result.returncode != 0:
        last = (result.stderr.strip().splitlines() or [f"exit {result.returncode}"])[-1]
        raise JobError(f"git {args[0]}: {last}")
    return result.stdout.strip()


def ok(repo, *args) -> bool:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True).returncode == 0


def run(handlers: dict, parser) -> int:
    """Everything after a bare `--` is the command of `verify`, kept out of argparse."""
    argv = sys.argv[1:]
    cut = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:cut])
    args.cmd = argv[cut + 1:]
    try:
        data = handlers[args.command](args)
    except JobError as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps(data))
    return 0


def lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


if __name__ == "__main__":
    sys.exit("jobkit is a library")
