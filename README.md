# omi-framework

A Claude Code plugin marketplace with four plugins: [`omi-skills`](omi-skills/README.md), [`omi-lint`](omi-lint/README.md), [`omi-board`](omi-board/README.md) and [`omi-squad`](omi-squad/README.md).

## omi-skills

`omi-skills` gives Claude Code one skill per job: brainstorm, plan, execute, debug, lean, review, review-feedback, audit, ui-design, e2e, commit, brief and setup.

If a workspace opts in with a `skills` section in `.omi/omi-setting.json`, the plugin also does two things:

- At the start of each session, it loads a short set of project conventions.
- At the end of every turn, omi-lint runs, which checks layout, naming and database rules.

Projects without that file get only the skills.

Any step a script can do (detecting apps, listing skills to turn off, the debt ledger, the checks) runs as a script, so it costs no model quota.

The skill table, hooks, config and omi-lint options are described in [omi-skills/README.md](omi-skills/README.md) and [omi-lint/README.md](omi-lint/README.md).

## omi-lint

`omi-lint` holds the layout, naming, architecture and database rules behind the one command
`omi-lint.py check|plan|baseline|db docs|entry|plan-check`, with the Stop hook. Install it like
omi-skills, with `omi-lint@omi-framework`. Details in [omi-lint/README.md](omi-lint/README.md).

## omi-board

`omi-board` is the workspace's task store: work items, milestones, plan import, file locks, the merge queue, agent runs and review findings in one SQLite file (`.omi/board/board.db`), behind a CLI with `--json`. Its `board` skill tells Claude when to import an approved plan, list work, or record a finding to fix later. Install it like omi-skills, with `omi-board@omi-framework`. Details in [omi-board/README.md](omi-board/README.md).

## Install

Install the plugin per workspace, never globally. Run these commands in the workspace folder that holds your repos, not in a repo root.

To install from GitHub:

```bash
claude plugin marketplace add omi-home/omi-framework
claude plugin install omi-skills@omi-framework --scope project
claude plugin install omi-lint@omi-framework --scope project
```

To install from a local clone, give the path to the clone instead:

```bash
claude plugin marketplace add ./omi-framework
claude plugin install omi-skills@omi-framework --scope project
claude plugin install omi-lint@omi-framework --scope project
```

Start a new session to load the skills. Then run `/omi-skills:setup` to opt the project in.

Requirements:

- Claude Code.
- Python 3.11+ on `PATH`, available as `python`. The hooks, omi-lint and `ui-design` need it.
- `e2e` also needs `playwright-cli`.

## Layout

```
.claude-plugin/marketplace.json   marketplace manifest
omi-skills/                       the plugin
  .claude-plugin/plugin.json      plugin manifest (name, version)
  core/core.md                    conventions printed at session start
  hooks/                          SessionStart hook (the Stop hook lives in omi-lint)
  scripts/omi-check.py            wrapper onto omi-lint's checker
  scripts/omi_setup.py            setup: app detection, skill isolation
  scripts/omi_debt.py             audit debt: shortcut ledger
  skills/<name>/SKILL.md          one folder per skill
  tests/                          tests for the skills, wrappers and hooks
omi-lint/                         the rules plugin
  scripts/omi-lint.py             the one lint command (check, plan, baseline, db ...)
  hooks/                          Stop hook
  tests/                          tests for the rules and the command
omi-board/                        the task store plugin
  scripts/omi_board.py            CLI entry point
  scripts/omi_board/              one feature folder per domain (domain/use_cases/adapters), plus web/ (model/use-cases/api/components per feature)
  skills/board/SKILL.md           the board skill
  docs/database/board.md          schema and erDiagram
  tests/                          tests for the CLI and the skill
```

## Develop

Run the tests from the repository root:

```bash
python -m unittest discover -s omi-skills/tests -v
python -m unittest discover -s omi-lint/tests -v
python -m unittest discover -s omi-board/tests -v
```

After you change the plugin, refresh the installed copy with `claude plugin marketplace update omi-framework`.

## License

The code is under the MIT License; see [LICENSE](LICENSE). Some skills are adapted from other open-source projects (MIT and Apache-2.0). [omi-skills/NOTICE](omi-skills/NOTICE) lists the credits and licenses for those projects.
