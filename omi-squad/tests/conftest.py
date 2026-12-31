"""Pytest setup: the tests folder on sys.path, so helpers and fakes import from any test folder, and the board called
in the test's own process."""
import sys
from pathlib import Path
from unittest import mock

import pytest

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from fake_board import in_process
from omi_squad.shared.adapters.board_client import BoardClient


@pytest.fixture(autouse=True)
def board_in_process(request):
    """Every board call without a new Python, unless the test is marked `real_board`."""
    if request.node.get_closest_marker("real_board"):
        yield
        return
    with mock.patch.object(BoardClient, "_run", in_process(BoardClient._run)):
        yield
