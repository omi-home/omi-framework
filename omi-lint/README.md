# omi-lint

The rules of `omi-check` in their own plugin: layout, naming, architecture layers and database
conventions for Go, Python, React, Next.js and .NET apps and PostgreSQL database projects,
checked from `.omi/omi-setting.json` (`skills` section). `omi-skills` keeps thin wrappers of the
same script names, so an existing `omi-check.py` call keeps working.

## Install (project scope)

Run in the workspace folder that holds your repos, never in a repo root:

```bash
claude plugin marketplace add omi-home/omi-framework
claude plugin install omi-lint@omi-framework --scope project
```

Requires Python 3.11+ (stdlib only).

## Commands

`python omi-lint/scripts/omi-check.py [--root DIR] [--warn] [--json] [--summary] [--write-baseline] [--plan PATH]`
checks a workspace (exit 0 clean, 1 new violations, 2 invalid config); `--write-baseline` accepts
the current violations into `.omi/state/baseline.json`.

- `omi_db_docs.py [--root DIR] [--app PATH] [--tables a,b,...] [--list]` prints the Mermaid
  erDiagram of a project's database.
- `omi_db_entry.py [--root DIR] [--app PATH] [--check]` writes a PostgreSQL database project's
  `schema.sql` in load order.
- `omi_db_plan_check.py <script.sql>` flags risky statements in a generated deploy script.

The Stop hook runs the check when a turn ends and blocks once per distinct set of new violations.
