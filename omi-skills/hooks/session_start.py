"""SessionStart hook: print the always-on core when .omi/omi-setting.json has `skills` (or the legacy
.omi-skills.json exists); silent otherwise."""
import sys
from pathlib import Path

from _common import PLUGIN, SCRIPTS, project_root, read_payload
from omi_skills.shared.adapters.lint_plugin import INSTALL, locate
from omi_skills.shared.domain.config import LEGACY_CONFIG, ConfigError
from omi_skills.shared.domain.layer_table import describe as describe_layers
from omi_skills.shared.adapters.settings_file import load_config


def describe(cfg) -> str:
    def one(app):
        extra = f", {app.database}" if app.database else ""
        return f"{app.path}/ ({app.stack}{extra})"
    return ", ".join(one(a) for a in cfg.apps) or "no app yet"


def verify_commands(cfg) -> list[str]:
    """Top-level commands first, then each app's `verify` and `lint`, run inside the app folder."""
    cmds = list(cfg.verify)
    for app in cfg.apps:
        folder = f'"{app.path}"' if " " in app.path else app.path
        cmds += [c if app.path == "." else f"cd {folder} && {c}" for c in [*app.verify, *(cmd.run for cmd in app.lint)]]
    return cmds


def main() -> None:
    root = project_root(read_payload())
    try:
        cfg = load_config(root)
    except ConfigError as e:
        print(f"omi-skills: config is invalid, conventions not loaded: {e}")
        return
    if cfg is None:
        return
    if cfg.source == LEGACY_CONFIG:
        print(f"omi-skills: {LEGACY_CONFIG} is deprecated; run omi_setup.py migrate")
    core = (PLUGIN / "core" / "core.md").read_text(encoding="utf-8")
    # --root: the Bash tool has no CLAUDE_PROJECT_DIR, and after a `cd` the cwd is not the project.
    # The interpreter running this hook: macOS and most Linux have python3 but no `python`.
    # The located omi-lint names the command; without it the conventions still load, with a notice.
    python = Path(sys.executable).name.removesuffix(".exe")
    lint = locate(root)
    if lint is not None and not (lint / "scripts" / "omi-lint.py").is_file():
        lint = None
    if lint is None:
        print(f"omi-skills: omi-lint is not installed, nothing checks the conventions: {INSTALL}")
        check = f'{python} "{(SCRIPTS / "omi-check.py").as_posix()}" --root "{root.as_posix()}"'
    else:
        check = f'{python} "{(lint / "scripts" / "omi-lint.py").as_posix()}" check --root "{root.as_posix()}"'
    verify = verify_commands(cfg)
    if not verify:
        core = core.replace("`{verify}` and ", "")
    layer_lines = [line for app in cfg.apps if app.layers for line in describe_layers(app.path, app.layers)]
    if layer_lines:
        lines = core.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if line.startswith("- **Feature-based layout.**"):
                block = [text + "\n" for text in layer_lines]
                lines[i + 1:i + 1] = block
                break
        core = "".join(lines)
    print(core.replace("{stack}", describe(cfg))
              .replace("{verify}", "; ".join(verify))
              .replace("{check}", check), end="")


if __name__ == "__main__":
    main()
