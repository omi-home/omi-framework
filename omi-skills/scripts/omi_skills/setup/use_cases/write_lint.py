"""write_lint: the linter config of an app from the templates, and its lint command in `lint`."""
import json

from ..domain.lint_rules import CONFIG_NAMES, IMPORT_LINE, LEGACY_ESLINT, INSTALL_HINTS, LINT_COMMANDS, OMI_ESLINT, go_rules_to_add
from ..ports import AppFiles, SettingsFile, Templates


def _is_command(entry, command: str) -> bool:
    return entry == command or (isinstance(entry, dict) and entry.get("run") == command)


def add_lint(app: dict, command: str) -> str | None:
    """Put `command` in the app's `lint`, taking it out of `verify`; return the line to print, or None."""
    lint = app.setdefault("lint", [])
    listed = any(_is_command(e, command) for e in lint)
    moved = [e for e in app.get("verify", []) if _is_command(e, command)]
    if moved:
        app["verify"] = [e for e in app["verify"] if not _is_command(e, command)]
    if not listed:
        entry = moved[0] if moved else command
        if isinstance(entry, dict):
            entry = {k: v for k, v in entry.items() if k != "coverage"}  # refused in `lint`
        lint.append(entry)
    if moved:
        return f"moved {command} from verify to lint"
    return None if listed else f"added {command} to lint"


def find_app(data: dict, app_path: str) -> tuple[str, dict]:
    """The app's path in the settings' form, and its entry in the skills config."""
    path = app_path.replace("\\", "/").removeprefix("./").strip("/") or "."
    apps = (data.get("skills") or {}).get("apps") or []
    app = next((a for a in apps if (str(a.get("path", "")).removeprefix("./").strip("/") or ".") == path), None)
    if app is None:
        raise ValueError(f"no app '{path}' in the skills config")
    return path, app


def _legacy_eslint(folder, files) -> str | None:
    """Name of the app's eslint 8 style config (a file or `eslintConfig` in package.json), or None."""
    for name in LEGACY_ESLINT:
        if files.present(folder / name):
            return name
    if files.present(folder / "package.json"):
        try:
            if "eslintConfig" in json.loads(files.read(folder / "package.json")):
                return "package.json (eslintConfig)"
        except (ValueError, TypeError):
            pass
    return None


def write_lint(root, app_path: str, templates: Templates, files: AppFiles,
               settings: SettingsFile) -> list[str]:
    """Write what the app lacks, add the lint command once; return the lines to print."""
    data = settings.read(root) or {}
    path, app = find_app(data, app_path)
    if "layers" in app:
        raise ValueError(f"app '{path}' declares its own layers; the template is for the feature layout")
    if data["skills"].get("architecture") is not True:
        raise ValueError("architecture rules are off: the linter configs carry the layer rules; "
                         'set "architecture": true in the skills section first')
    stack = app.get("stack")
    if stack not in LINT_COMMANDS:
        raise ValueError(f"stack {stack} has no linter config (go, react, nextjs and typescript have)")

    folder = root / path
    own = next((n for n in CONFIG_NAMES[stack] if files.present(folder / n)), None)
    legacy = None if stack == "go" or own else _legacy_eslint(folder, files)
    lines = []
    shipped = templates.lint(stack)
    for name, text in shipped.items():
        if name == OMI_ESLINT or not (own or legacy):
            if not files.present(folder / name):
                files.write(folder / name, text)
                lines.append(f"created {(folder / name).relative_to(root).as_posix()}")
    if legacy:
        lines.append(f"kept {legacy} (an eslint 8 style config; eslint 9+ reads only eslint.config.*)")
        lines.append(f"create eslint.config.* from your rules, then add: {IMPORT_LINE}")
        lines.append("and spread the array into the exported config, last: ...omi")
    elif own:
        shown = (folder / own).relative_to(root).as_posix()
        lines.append(f"kept {shown}")
        if stack == "go":
            add = go_rules_to_add(files.read(folder / own), shipped.get(".golangci.yml", ""))
            if add:
                lines.append(f"add to {shown} (merge into its linters section, as YAML):")
                lines.extend(add)
        elif OMI_ESLINT not in files.read(folder / own):
            lines.append(f'add to {shown}: {IMPORT_LINE}')
            lines.append("and spread the array into the exported config, last: ...omi")
    change = add_lint(app, LINT_COMMANDS[stack])
    if change:
        settings.save(root, data)
        lines.append(f"{change} of {path}")
    lines.append(f"install if missing: {INSTALL_HINTS[stack]}")
    return lines
