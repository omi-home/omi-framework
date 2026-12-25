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


def _given_root(argv) -> Path | None:
    """A --root X / --root=X argument or CLAUDE_PROJECT_DIR, or None when none is given."""
    for i, arg in enumerate(argv):
        if arg == "--root" and i + 1 < len(argv):
            return Path(argv[i + 1])
        if arg.startswith("--root="):
            return Path(arg[len("--root="):])
    given = os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(given) if given else None


def _overridden(home: Path) -> bool:
    """True when locate() would not consult the installed-plugins file for this home.

    A set OMI_LINT_DIR is authoritative, and a sibling omi-lint folder beside this
    checkout wins over an installed plugin; either way no parent folder is tried.
    """
    return bool(os.environ.get("OMI_LINT_DIR")) or (PLUGIN_DIR.parent / "omi-lint").is_dir()


def _workspace(argv, home: Path = Path.home(), cwd: Path | None = None) -> Path | None:
    """The workspace folder for locate(): a given --root/CLAUDE_PROJECT_DIR as it is, else
    the current folder or the nearest folder above it that has omi-lint installed.

    When OMI_LINT_DIR is set or a sibling omi-lint exists, locate() ignores the
    workspace, so the current folder is taken as it is and no parent is tried.
    """
    given = _given_root(argv)
    if given is not None:
        return given
    here = Path(cwd) if cwd is not None else Path(os.getcwd())
    if _overridden(home):
        return here
    for folder in (here, *here.resolve().parents):
        if locate(folder, home) is not None:
            return folder
    return None


def _root(argv) -> Path:
    for i, arg in enumerate(argv):
        if arg == "--root" and i + 1 < len(argv):
            return Path(argv[i + 1])
        if arg.startswith("--root="):
            return Path(arg[len("--root="):])
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def run(name: str) -> int:
    """Run omi-lint's script of this name with this interpreter and argv; inherit stdin/stdout.

    Without --root and without CLAUDE_PROJECT_DIR the workspace is the current folder
    or the nearest folder above it that has omi-lint installed; a given root is taken
    as it is. The script itself still runs in the current folder with the same arguments.
    """
    workspace = _workspace(sys.argv[1:])
    plugin = locate(workspace) if workspace is not None else None
    script = plugin / "scripts" / name if plugin else None
    if script is None or not script.is_file():
        print(INSTALL, file=sys.stderr)
        return 2
    return subprocess.run([sys.executable, str(script), *sys.argv[1:]]).returncode
