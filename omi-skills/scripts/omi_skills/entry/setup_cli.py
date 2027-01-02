"""setup_cli entry: detect, migrate, isolation, scaffold, lint and field-feedback commands."""
import argparse
import json
import os
import sys
from pathlib import Path

from omi_skills.setup.adapters.app_files import AppFiles
from omi_skills.setup.adapters.claude_settings import ClaudeSettings
from omi_skills.setup.adapters.omi_settings import SettingsFile
from omi_skills.setup.adapters.project_tree import ProjectTree
from omi_skills.setup.adapters.templates import Templates
from omi_skills.setup.use_cases.apply_isolation import apply_isolation
from omi_skills.setup.use_cases.detect import detect
from omi_skills.setup.use_cases.isolation import isolation
from omi_skills.setup.use_cases.migrate import migrate
from omi_skills.setup.use_cases.scaffold import scaffold
from omi_skills.setup.use_cases.write_field_feedback import write_field_feedback
from omi_skills.setup.use_cases.write_lint import write_lint
from omi_skills.setup.use_cases.write_skills import repo_root_error, write_skills
from omi_skills.setup.use_cases.write_style_check import write_style_check
from omi_skills.shared.domain.config import SETTINGS_PATH
from omi_skills.shared.domain.stacks import NO_SCAFFOLD, STACKS


def _print_detect(result: dict) -> None:
    print(json.dumps(result["config"], indent=2, ensure_ascii=False))
    for n in result["notes"]:
        print(f"note: {n}")


def _print_isolation(result: dict) -> None:
    flagged = 0
    for p in result["plugins"]:
        mark = f"overlaps {', '.join(p['jobs'])}" if p["jobs"] else "no overlap found"
        flagged += bool(p["jobs"])
        print(f"plugin {p['id']} ({p['source']}): {mark}")
        if p["skills"]:
            print(f"  skills: {', '.join(p['skills'])}")
    for s in result["skills"]:
        mark = f"overlaps {', '.join(s['jobs'])}" if s["jobs"] else "no overlap found"
        flagged += bool(s["jobs"])
        print(f"skill {s['name']} ({s['source']}): {mark}")
    for n in result["notes"]:
        print(f"note: {n}")
    if not result["plugins"] and not result["skills"]:
        print("omi-setup: no skills from other sources found on disk")
    else:
        print(f"omi-setup: {flagged} overlapping; turn off with: isolation --apply <plugin@marketplace|skill> ...")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omi-setup")
    p.add_argument("command", choices=("detect", "migrate", "isolation", "scaffold", "lint", "field-feedback"))
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--json", action="store_true")
    p.add_argument("--write", action="store_true", help=f"detect: add the skills section to {SETTINGS_PATH}, or fill in one that has no apps")
    p.add_argument("--apply", nargs="+", metavar="ID", help="isolation: plugin ids or skill names to turn off")
    p.add_argument("--app", help="scaffold, lint: app path, relative to the root")
    p.add_argument("--tokens", metavar="FILE", help="lint: write only the style check; FILE, inside the app, is the home of its raw style values")
    p.add_argument("--stack", help="scaffold: " + " | ".join(s for s in STACKS if s not in NO_SCAFFOLD))
    p.add_argument("--name", help="scaffold: name for {{name}} (default: the app folder's name)")
    p.add_argument("--database", help="scaffold: postgres, for stack database")
    p.add_argument("--workspace", help="field-feedback: the framework workspace that holds .omi/board/board.db")
    p.add_argument("--no-project-label", action="store_true", help="field-feedback: reports carry no project name")
    p.add_argument("--redact", nargs="*", default=[], metavar="WORD", help="field-feedback: words to redact")
    p.add_argument("--home", default=str(Path.home()), help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    root = Path(args.root).resolve()  # project-scoped plugins are matched by absolute path
    tree, settings, claude, templates = ProjectTree(), SettingsFile(), ClaudeSettings(), Templates()

    if args.command == "scaffold":
        if not args.app or not args.stack:
            p.error("scaffold needs --app and --stack")
        if args.stack in NO_SCAFFOLD:
            print(f"omi-setup: stack {args.stack} has no scaffold", file=sys.stderr)
            return 1
        try:
            # shortcut: reads .omi/omi-setting.json only, a legacy .omi-skills.json with layers is not refused; drop with the legacy file
            created = scaffold(root, args.app, args.stack, templates, args.name, args.database,
                               settings.read(root))
        except ValueError as e:
            print(f"omi-setup: {e}", file=sys.stderr)
            return 2
        for path in created:
            print(f"created {path}")
        total = templates.count(templates.directory(args.stack, args.database))
        print(f"omi-setup: {len(created)} created, {total - len(created)} already there")
        return 0

    if args.command == "lint":
        if not args.app:
            p.error("lint needs --app")
        try:
            if args.tokens is None:
                lines = write_lint(root, args.app, templates, AppFiles(), settings)
            else:
                lines = write_style_check(root, args.app, args.tokens, templates, AppFiles(), settings)
        except ValueError as e:
            print(f"omi-setup: {e}", file=sys.stderr)
            return 1
        for line in lines:
            print(line)
        return 0

    if args.command == "field-feedback" and not args.workspace:
        p.error("field-feedback needs --workspace")

    if args.command in ("migrate", "field-feedback") or (args.command == "detect" and args.write):
        error = repo_root_error(root, tree)
        if error:
            print(error, file=sys.stderr)
            return 2

    if args.command == "migrate":
        try:
            lines = migrate(root, settings)
        except ValueError as e:
            print(f"omi-setup: {e}", file=sys.stderr)
            return 1
        for line in lines:
            print(line)
        return 0

    if args.command == "field-feedback":
        try:
            write_field_feedback(root, Path(args.workspace).resolve(), not args.no_project_label, args.redact, settings)
        except ValueError as e:
            print(f"omi-setup: {e}", file=sys.stderr)
            return 1
        print(f"omi-setup: wrote {SETTINGS_PATH} (field_feedback)")
        return 0

    if args.command == "detect":
        result = detect(root, tree)
        if args.write:
            try:
                write_skills(root, result["config"], settings)
            except ValueError as e:
                print(f"omi-setup: {e}", file=sys.stderr)
                return 1
            # A filled section keeps its own keys, so show what was saved, not the proposal.
            result["config"] = settings.read(root)["skills"]
            if result["config"].get("architecture"):
                result["notes"] = [n for n in result["notes"] if not n.startswith("architecture rules are off")]
        print(json.dumps(result, ensure_ascii=False)) if args.json else _print_detect(result)
        if args.write:
            stream = sys.stderr if args.json else sys.stdout
            print(f"omi-setup: wrote {SETTINGS_PATH} (skills)", file=stream)
            if not result["config"]["apps"]:
                print("omi-setup: no app found yet; run detect --write again once one exists", file=stream)
        return 0

    if args.apply:
        for line in apply_isolation(root, args.apply, claude):
            print(line)
        print("omi-setup: settings updated")
        return 0
    result = isolation(root, Path(args.home), claude)
    print(json.dumps(result, ensure_ascii=False)) if args.json else _print_isolation(result)
    return 0
