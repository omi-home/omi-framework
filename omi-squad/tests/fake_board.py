"""The board of this checkout, called in the test's own process: its real code and a real board.db run, only the new
Python of each call goes away."""
import io
import subprocess
import sys
import threading
import traceback
from contextlib import contextmanager
from pathlib import Path

from helpers import PLUGIN

SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
if str(SCRIPT.parent) not in sys.path:
    sys.path.insert(0, str(SCRIPT.parent))

from omi_board.entry.cli import main as board_cli

_LOCK = threading.Lock()


class _ThreadStream:
    """A sys stream that is `own` for the thread that made it and stays `shared` for every other one."""

    def __init__(self, own, shared):
        self.own, self.shared, self.thread = own, shared, threading.get_ident()

    def __getattr__(self, name):
        return getattr(self.own if threading.get_ident() == self.thread else self.shared, name)


@contextmanager
def _own_streams(**streams):
    placed = {name: _ThreadStream(own, getattr(sys, name)) for name, own in streams.items()}
    for name, stream in placed.items():
        setattr(sys, name, stream)
    try:
        yield
    finally:
        for name, stream in placed.items():
            stream.thread = None
            if getattr(sys, name) is stream:   # else another thread redirected it meanwhile: leave that alone
                setattr(sys, name, stream.shared)


def _pipe(text: str = "") -> io.TextIOWrapper:
    return io.TextIOWrapper(io.BytesIO(text.encode("utf-8")), encoding="utf-8")


def _read(pipe: io.TextIOWrapper) -> str:
    pipe.seek(0)
    return pipe.read()


def run_board(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    """What `omi_board.py <argv>` gives: exit code, stdout and stderr."""
    out, err = _pipe(), _pipe()
    with _LOCK, _own_streams(stdin=_pipe(stdin or ""), stdout=out, stderr=err):
        try:
            code = board_cli.main(argv)
        except SystemExit as exc:
            code = exc.code or 0
            if not isinstance(code, int):   # sys.exit("message")
                print(code, file=err)
                code = 1
        except Exception:   # noqa: BLE001 - the script would end with this traceback
            traceback.print_exc(file=err)
            code = 1
    return subprocess.CompletedProcess(argv, code, _read(out), _read(err))


def in_process(start_process):
    """A stand-in for `BoardClient._run`: this checkout's board runs here, another script with `start_process`."""
    def _run(client, *args, stdin=None, timeout=None):
        if client.script.resolve() != SCRIPT.resolve():
            return start_process(client, *args, stdin=stdin, timeout=timeout)
        return run_board(["--root", str(client.root), *map(str, args), "--json", "--actor", "squad"], stdin)
    return _run
