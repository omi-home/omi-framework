"""Shared test helpers: build throwaway projects and import omi_skills."""
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPTS = PLUGIN / "scripts"
LINT_SCRIPTS = PLUGIN.parent / "omi-lint" / "scripts"
for _folder in (SCRIPTS, LINT_SCRIPTS):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))


def make_project(tmp, config, files, legacy=False):
    """Write files under tmp, then the config unless it is None: `.omi/omi-setting.json` as
    {"version": 1, "skills": config} (a str config is the whole file), or `.omi-skills.json` if legacy."""
    root = Path(tmp)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    if config is not None:
        if legacy:
            raw, target = (config if isinstance(config, str) else json.dumps(config)), root / ".omi-skills.json"
        else:
            raw = config if isinstance(config, str) else json.dumps({"version": 1, "skills": config})
            target = root / ".omi/omi-setting.json"
            target.parent.mkdir(exist_ok=True)
        target.write_text(raw, encoding="utf-8")
    return root


def run_main(argv):
    """Run omi_lint.entry.check_cli.main, return (exit code, stdout+stderr)."""
    import omi_lint.entry.check_cli as cli
    from contextlib import redirect_stderr
    buf = io.StringIO()
    with redirect_stdout(buf), redirect_stderr(buf):
        code = cli.main(argv)
    return code, buf.getvalue()
