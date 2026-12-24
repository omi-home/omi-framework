# omi-skills: project conventions (always on)

Project: {stack}

- **Lean code.** Make the smallest change that fully solves the task: reuse what exists, add no speculative abstraction, option or config, fix root causes, and give non-trivial logic one small check. Mark a deliberate shortcut with `shortcut: <limit>, <when to upgrade>`. The `lean` skill has the details.
- **Feature-based layout.** Code for a feature lives in that feature's folder. Only code that is truly shared goes in `shared` (Go: `internal/platform`). Do not create new top-level folders. The `backend` and `database` skills have the details.
{layers}
- **SOLID and Clean Architecture.** One responsibility per file. Inside each feature: domain/ (pure), use_cases/ (one per file), ports.py, adapters/; shared/ and entry/ beside the features. domain never does I/O; use_cases use ports, never adapters. Tests mirror modules one to one. No section dividers. The backend skill has the layout per stack.
- **Each ecosystem's own conventions.** Every language and database keeps its own casing: Go and Python files snake_case, .NET PascalCase, React components PascalCase, folders kebab-case; PostgreSQL snake_case, MSSQL PascalCase. Table and column names are full words. Every column that references another table has a real foreign key. Every table has a primary key plus created/updated timestamps. Any schema change also updates the docs: `database/<Db>/docs/` for a database project, `<app>/docs/database/` for migrations (erDiagram plus one line per table).
- **Verify before claiming done.** Run `{verify}` and `{check}`, read the output, and only then say done, fixed or passing. When a turn ends, omi-check runs again; new violations must be fixed, or the user decides to accept them with `--write-baseline`.
- **Framework gaps.** When omi-framework itself gets in the way (wrong skill guidance, a framework-caused stop, an omi-check false positive, a missing script step), file it with the `framework-feedback` skill without asking, then tell the user in one line.
- **Reply in the user's language.**
