"""Find the omi-lint plugin: OMI_LINT_DIR, the sibling folder of this checkout, or this workspace's install."""
import json
import os
import subprocess
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[4]
INSTALL = "claude plugin install omi-lint@omi-framework --scope project"


def _same(a: str, b: Path) -> bool:
    return os.path.normcase(os.path.normpath(a)).lower() == os.path.normcase(os.path.normpath(str(b))).lower()


def locate(root: Path, home: Path = Path.home()) -> Path | None:
    """Omi-lint root folder, or None when there is none. A set OMI_LINT_DIR is authoritative."""
    override = os.environ.get("OMI_LINT_DIR")
    if override:
        return Path(override)
    sibling = PLUGIN_DIR.parent / "omi-lint"
    if sibling.is_dir():
        return sibling
    installed = Path(home) / ".claude" / "plugins" / "installed_plugins.json"
    try:
        entries = json.loads(installed.read_text(encoding="utf-8")).get("plugins", {}).get("omi-lint@omi-framework", [])
    except (OSError, ValueError, AttributeError):
        entries = []
    for entry in entries:
        if isinstance(entry, dict) and entry.get("projectPath") and _same(entry["projectPath"], Path(root).resolve()):
            return Path(entry["installPath"])
    return None


def _root(argv) -> Path:
    for i, arg in enumerate(argv):
        if arg == "--root" and i + 1 < len(argv):
            return Path(argv[i + 1])
        if arg.startswith("--root="):
            return Path(arg[len("--root="):])
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def run(name: str) -> int:
    """Run omi-lint's script of this name with this interpreter and argv; inherit stdin/stdout."""
    plugin = locate(_root(sys.argv[1:]))
    script = plugin / "scripts" / name if plugin else None
    if script is None or not script.is_file():
        print(INSTALL, file=sys.stderr)
        return 2
    return subprocess.run([sys.executable, str(script), *sys.argv[1:]]).returncode
