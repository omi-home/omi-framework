"""The container jobs of this checkout, called in the test's own process: their real code and git commands run, only
the new Python of each call goes away."""
import os
import runpy
import subprocess
import sys
import threading
import traceback
from contextlib import contextmanager
from unittest import mock

from fake_board import _own_streams, _pipe, _read
from helpers import JOBS

if str(JOBS) not in sys.path:
    sys.path.insert(0, str(JOBS))

_LOCK = threading.Lock()


@contextmanager
def _own_env(env: dict | None):
    if not env:
        yield
        return
    before = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        yield
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run_job(name: str, argv: list[str], env: dict | None = None) -> subprocess.CompletedProcess:
    """What `python3 <name>.py <argv>` gives: exit code, stdout and stderr."""
    script = JOBS / f"{name}.py"
    out, err = _pipe(), _pipe()
    with _LOCK, _own_streams(stdout=out, stderr=err), \
            mock.patch.object(sys, "argv", [str(script), *argv]), _own_env(env):
        try:
            runpy.run_path(str(script), run_name="__main__")
            code = 0
        except SystemExit as exc:
            code = exc.code or 0
        except Exception:   # noqa: BLE001 - the script would end with this traceback
            traceback.print_exc(file=err)
            code = 1
    return subprocess.CompletedProcess(argv, code, _read(out), _read(err))
