"""Shared test helpers: build throwaway projects and import omi_check."""
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPTS = PLUGIN / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def make_project(tmp, config, files):
    """Write `.omi-skills.json` (unless config is None) and files under tmp."""
    root = Path(tmp)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    if config is not None:
        raw = config if isinstance(config, str) else json.dumps(config)
        (root / ".omi-skills.json").write_text(raw, encoding="utf-8")
    return root


def run_main(argv):
    """Run omi_check.cli.main, return (exit code, stdout)."""
    from omi_check import cli
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli.main(argv)
    return code, buf.getvalue()
