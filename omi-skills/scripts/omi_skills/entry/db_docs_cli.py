"""Database CLI: print the Mermaid erDiagram of a project's database."""
import argparse
import os
import sys
from pathlib import Path

from omi_skills.database.adapters.migration_files import MigrationFiles
from omi_skills.database.domain.er_diagram import er_diagram
from omi_skills.database.use_cases.schema import schema
from omi_skills.shared.adapters.settings_file import load_config
from omi_skills.shared.domain.config import App, ConfigError


def _pick(cfg, wanted: str | None) -> App:
    apps = [a for a in cfg.apps if a.database and a.migrations]
    if wanted is not None:
        path = wanted.replace("\\", "/").removeprefix("./").strip("/") or "."
        for a in apps:
            if a.path == path:
                return a
        raise ConfigError(f"no app with a database at '{path}'")
    projects = [a for a in apps if a.stack == "database"]
    candidates = projects or apps
    if not candidates:
        raise ConfigError("no app with a database in .omi/omi-setting.json (skills)")
    if len(candidates) > 1:
        raise ConfigError(f"several apps with a database ({', '.join(a.path for a in candidates)}); pass --app")
    return candidates[0]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omi_db_docs", description="Print the erDiagram of the project's database.")
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--app", help="app path, when more than one app has a database")
    p.add_argument("--tables", help="comma-separated tables to draw (relationships to others are kept)")
    p.add_argument("--list", action="store_true", help="print table names only")
    args = p.parse_args(argv)
    root = Path(args.root)
    try:
        cfg = load_config(root)
        if cfg is None:
            raise ConfigError(f"no .omi/omi-setting.json (skills) in {root}")
        app = _pick(cfg, args.app)
    except ConfigError as e:
        print(f"omi_db_docs: {e}", file=sys.stderr)
        return 2
    tables = schema(cfg, app, MigrationFiles())
    if args.list:
        for name in tables:
            print(name)
        return 0
    only = {value.strip() for value in args.tables.split(",") if value.strip()} if args.tables else None
    print(er_diagram(tables, only))
    return 0
