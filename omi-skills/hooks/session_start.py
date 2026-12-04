"""SessionStart hook: print the always-on core for projects with .omi-skills.json; silent otherwise."""
import sys
from pathlib import Path

from _common import PLUGIN, SCRIPTS, project_root, read_payload
from omi_check.config import CONFIG_NAME, ConfigError, load_config


def describe(cfg) -> str:
    def one(app):
        extra = f", {app.database}" if app.database else ""
        return f"{app.path}/ ({app.stack}{extra})"
    return ", ".join(one(a) for a in cfg.apps)


def main() -> None:
    root = project_root(read_payload())
    try:
        cfg = load_config(root)
    except ConfigError as e:
        print(f"omi-skills: {CONFIG_NAME} is invalid, conventions not loaded: {e}")
        return
    if cfg is None:
        return
    core = (PLUGIN / "core" / "core.md").read_text(encoding="utf-8")
    # --root: the Bash tool has no CLAUDE_PROJECT_DIR, and after a `cd` the cwd is not the project.
    # The interpreter running this hook: macOS and most Linux have python3 but no `python`.
    python = Path(sys.executable).name.removesuffix(".exe")
    check = f'{python} "{(SCRIPTS / "omi-check.py").as_posix()}" --root "{root.as_posix()}"'
    if not cfg.verify:
        core = core.replace("`{verify}` and ", "")
    print(core.replace("{stack}", describe(cfg))
              .replace("{verify}", "; ".join(cfg.verify))
              .replace("{check}", check), end="")


if __name__ == "__main__":
    main()
