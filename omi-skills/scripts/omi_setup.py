#!/usr/bin/env python3
"""Setup helpers, so the setup skill runs scripts instead of reading files itself.

python omi_setup.py detect    [--root DIR] [--json] [--write]
python omi_setup.py migrate   [--root DIR]
python omi_setup.py isolation [--root DIR] [--json] [--apply ID ...]
python omi_setup.py scaffold  [--root DIR] --app PATH --stack S [--name N] [--database D]

detect:    finds apps, stacks, databases, migrations folders and verify commands; prints
           the proposed `skills` section (--write adds it to .omi/omi-setting.json if it has none).
migrate:   moves a legacy .omi-skills.json and .omi-skills/ state into .omi/omi-setting.json
           (section `skills`) and .omi/state/.
isolation: lists skills from other sources visible in the project, flags the ones that do
           an omi job, and with --apply turns them off in <root>/.claude/settings.json.
scaffold:  copies templates/<stack>/ (database: templates/database/<engine>/) into the app,
           naming {{name}} in the stack's casing; never overwrites a file.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from omi_skills.entry.setup_cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
