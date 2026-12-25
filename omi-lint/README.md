# omi-lint

The rules of `omi-check` in their own plugin: layout, naming, architecture layers and database
conventions for Go, Python, React, Next.js and .NET apps and PostgreSQL database projects,
checked from `.omi/omi-setting.json` (`skills` section). `omi-skills` keeps thin wrappers of the
old script names, so an existing `omi-check.py` call keeps working.

## Install (project scope)

Run in the workspace folder that holds your repos, never in a repo root:

```bash
claude plugin marketplace add omi-home/omi-framework
claude plugin install omi-lint@omi-framework --scope project
```

Requires Python 3.11+ (stdlib only). A missing omi-lint is an error with that install command,
never a clean result.

## Commands

One command, `omi-lint.py`, with subcommands. Each calls the code behind the old script and
keeps its exit codes (0 clean, 1 new violations, 2 invalid config).

```bash
python omi-lint/scripts/omi-lint.py check [--root DIR] [--warn] [--json] [--summary] [--write-baseline] [--plan PATH]
python omi-lint/scripts/omi-lint.py plan PATH [--root DIR] [--repo PATH] [--tasks N,N,...]
python omi-lint/scripts/omi-lint.py baseline [--root DIR]
python omi-lint/scripts/omi-lint.py db docs [--root DIR] [--app PATH] [--tables a,b,...] [--list]
python omi-lint/scripts/omi-lint.py db entry [--root DIR] [--app PATH] [--check]
python omi-lint/scripts/omi-lint.py db plan-check <script.sql>
```

- `check` checks a workspace; `--write-baseline` accepts the current violations into
  `.omi/state/baseline.json`. In text form it ends with `architecture: off (skills.architecture)`
  when that group is off; `--json` then carries `"off": ["architecture"]`. The old
  `omi-check.py` prints neither, so its output stays as it was.
- `plan PATH` checks a plan's `Create:` paths against the layout (the old `--plan PATH` job).
- `baseline` accepts all current violations (the old `--write-baseline`).
- `db docs` prints the Mermaid erDiagram of a project's database.
- `db entry` writes a PostgreSQL database project's `schema.sql` in load order.
- `db plan-check` flags risky statements in a generated deploy script.

The old scripts still work with the same arguments, output and exit codes:
`omi-check.py`, `omi_db_docs.py`, `omi_db_entry.py` and `omi_db_plan_check.py` in `scripts/`.

The Stop hook runs the check when a turn ends and blocks once per distinct set of new violations.
