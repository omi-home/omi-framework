"""write_lint: the linter config of an app from the templates, and its lint command in `verify`."""
from ..domain.lint_rules import CONFIG_NAMES, IMPORT_LINE, INSTALL_HINTS, LINT_COMMANDS, OMI_ESLINT
from ..ports import AppFiles, SettingsFile, Templates


def _has_command(verify: list, command: str) -> bool:
    return any(e == command or (isinstance(e, dict) and e.get("run") == command) for e in verify)


def write_lint(root, app_path: str, templates: Templates, files: AppFiles,
               settings: SettingsFile) -> list[str]:
    """Write what the app lacks, add the lint command once; return the lines to print."""
    path = app_path.replace("\\", "/").removeprefix("./").strip("/") or "."
    data = settings.read(root) or {}
    apps = (data.get("skills") or {}).get("apps") or []
    app = next((a for a in apps if (str(a.get("path", "")).removeprefix("./").strip("/") or ".") == path), None)
    if app is None:
        raise ValueError(f"no app '{path}' in the skills config")
    if data["skills"].get("architecture") is not True:
        raise ValueError("architecture rules are off: the linter configs carry the layer rules; "
                         'set "architecture": true in the skills section first')
    stack = app.get("stack")
    if stack not in LINT_COMMANDS:
        raise ValueError(f"stack {stack} has no linter config (go, react and nextjs have)")

    folder = root / path
    own = next((n for n in CONFIG_NAMES[stack] if files.exists(folder / n)), None)
    lines = []
    for name, text in templates.lint(stack).items():
        if name == OMI_ESLINT or own is None:
            if not files.exists(folder / name):
                files.write(folder / name, text)
                lines.append(f"created {(folder / name).relative_to(root).as_posix()}")
    if own:
        shown = (folder / own).relative_to(root).as_posix()
        lines.append(f"kept {shown}")
        if stack != "go" and OMI_ESLINT not in files.read(folder / own):
            lines.append(f'add to {shown}: {IMPORT_LINE}')
            lines.append("and spread the array into the exported config, last: ...omi")
    verify = app.setdefault("verify", [])
    if not _has_command(verify, LINT_COMMANDS[stack]):
        verify.append(LINT_COMMANDS[stack])
        settings.save(root, data)
        lines.append(f"added {LINT_COMMANDS[stack]} to verify of {path}")
    lines.append(f"install if missing: {INSTALL_HINTS[stack]}")
    return lines
