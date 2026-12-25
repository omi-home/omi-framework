# Projects that keep migrations

For a backend app with `database` and a migrations folder (golang-migrate, Alembic, EF
Core migrations) and no database project. omi-lint reads the migration files with the
same naming, foreign-key and table rules, and wants `<app>/docs/database/` updated in the
same turn as a schema change.

- One change per migration, named for what it does (`000012_add_orders_note`).
- Write the down (rollback) step with every up step, where the tool supports it, and
  make it undo exactly that step.
- Never edit a migration that may have run anywhere (merged, deployed, shared). Fix
  forward with a new migration.
- No destructive change (drop, narrowing type change, `NOT NULL` on a filled column)
  unless the user asked for it; use expand/contract (`deploy.md`).
- Generated migrations (Alembic autogenerate, `dotnet ef migrations add`): read the
  generated file before keeping it; tools miss renames and emit drop plus add.
- Docs: `omi-lint.py db docs --app <app> --tables <changed>` prints the erDiagram from the
  migrations; put it in `<app>/docs/database/<feature>.md`.

Moving to a database project is the user's call (`setup` proposes it): the project then
becomes the source of truth and new migrations stop.
