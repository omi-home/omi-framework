import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from ...accounts.domain.account_rules import clean_secret
from ...items.domain import catalog
from ...shared.domain.errors import BoardError

NONE_WORDS = ("none", "")


def _leaf(subparsers, common, name, run, help_text):
    sp = subparsers.add_parser(name, parents=[common], help=help_text)
    sp.set_defaults(run=run)
    return sp


def _nullable(value):
    """`--risk none` clears a nullable field."""
    return None if value is not None and value.lower() in NONE_WORDS else value


def _file_arg(value):
    """`--file modify:a.py` -> ('modify', 'a.py'); `--file none` clears. A malformed value is a usage
    error (exit 2, like argparse), not a bad value (exit 1): no board was opened yet."""
    if value.lower() == "none":
        return ("none", None)
    action, sep, path = value.partition(":")
    if not sep or action not in catalog.FILE_ACTIONS or not path:
        raise argparse.ArgumentTypeError(
            f"'{value}' must be <create|modify|test>:<path> or none (e.g. modify:a.py)")
    return (action, path)


def _port(value):
    """0 (any free port) or a port whose fallback range port..port+9 stays within 65535."""
    from ..web.server import PORT_TRIES
    port = int(value) if value.isdigit() else -1
    if not 0 <= port <= 65535 - (PORT_TRIES - 1):
        raise argparse.ArgumentTypeError(f"'{value}' must be 0-{65535 - (PORT_TRIES - 1)}")
    return port


def _read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise BoardError(f"cannot read {path}: {exc.strerror}") from None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stdin_secret(value):
    """`--secret -` reads the secret from stdin; any other value would leak it through argv, so it is refused
    without echoing it."""
    if value is None:
        return None
    if value != "-":
        raise BoardError("--secret takes only '-' (read from stdin): a secret on the command line leaks")
    secret = clean_secret(sys.stdin.read())
    if secret is None:
        raise BoardError("--secret -: stdin was empty")
    return secret
