"""Database CLI: write a Postgres database project's schema.sql in load order."""
import argparse
import os
import sys
from pathlib import Path

from omi_skills.database.adapters.entry_file import EntryFile
from omi_skills.database.use_cases.write_entry import write_entry
from omi_skills.shared.adapters.file_source import FileSource
from omi_skills.shared.adapters.settings_file import load_config
from omi_skills.shared.domain.config import ConfigError


def _pick(cfg, wanted: str | None):
    apps = [a for a in cfg.apps if a.stack == "database" and a.database == "postgres"]
    if wanted is not None:
        path = wanted.replace("\\", "/").removeprefix("./").strip("/") or "."
        apps = [a for a in apps if a.path == path]
    if not apps:
        raise ConfigError("no PostgreSQL database project (stack 'database', database 'postgres')"
                          + (f" at '{wanted}'" if wanted else ""))
    if len(apps) > 1:
        raise ConfigError(f"several PostgreSQL database projects ({', '.join(a.path for a in apps)}); pass --app")
    return apps[0]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omi_db_entry", description="Write a Postgres database project's schema.sql.")
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--app", help="database project path, when there is more than one")
    p.add_argument("--check", action="store_true", help="exit 1 when schema.sql is out of date")
    args = p.parse_args(argv)
    root = Path(args.root)
    try:
        cfg = load_config(root)
        if cfg is None:
            raise ConfigError(f"no .omi/omi-setting.json (skills) in {root}")
        app = _pick(cfg, args.app)
    except ConfigError as e:
        print(f"omi_db_entry: {e}", file=sys.stderr)
        return 2
    code, line = write_entry(cfg, app, FileSource(), EntryFile(), args.check)
    print(line)
    return code
