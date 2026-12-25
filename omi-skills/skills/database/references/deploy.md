# Plan, review, apply (pgschema)

The object files are the desired state. A deploy is always: `omi-lint.py db entry` → `pgschema
plan` against the target → `omi-lint.py db plan-check` on the plan → a person reads it → apply
that plan. Never apply to a shared or production database yourself; hand the user the
reviewed plan and the command. `<scripts>` below is the located omi-lint plugin's `scripts/` folder
(`<omi-lint-dir>/scripts`, as session start names it).

Once per machine: `go install github.com/pgplex/pgschema@latest` (checked with 1.15).
Credentials come from `PGPASSWORD` (or `--password`), never written into a file.

```bash
python <scripts>/omi-lint.py db entry --root .
cd database/shop_db
pgschema plan --host <host> --db <db> --user <user> --schema public --file schema.sql \
  --output-sql plan.sql --output-json plan.json
python <scripts>/omi-lint.py db plan-check plan.sql
pgschema apply --host <host> --db <db> --user <user> --schema public --plan plan.json --lock-timeout 10s
```

- `plan` loads the files into an embedded PostgreSQL (no Docker), then diffs against the
  target. During development, plan against a local or dev database: an error there
  (`relation … does not exist`, a syntax error) is a build error in the files.
- pgschema plans one schema per run (`--schema`); keep a project to `public` unless the
  user needs more (several schemas are not verified yet).
- pgschema has no data-loss guard: a removed column is planned as `DROP COLUMN` even when
  it holds data. `omi-lint.py db plan-check` flags drops, type changes and primary-key drops;
  each flagged line needs the user's explicit yes.
- Apply the reviewed `plan.json`, not a fresh plan. If pgschema reports that the database
  changed since the plan, plan and review again.
- A file missing from `schema.sql` is planned as a `DROP`: omi-lint's `db-entry` rule
  and `omi-lint.py db entry` prevent that; never hand-edit `schema.sql`.
- Renames: pgschema's rename detection is not verified. Treat a rename as risky and do
  it by expand/contract below, unless the plan shows a plain `RENAME`.

## Risky changes: expand/contract

For a rename, a type change or a split on a table with data, deploy in steps, each its own
reviewed plan:
1. **Expand:** add the new column/table, nullable or with a default.
2. **Backfill:** copy the data in batches (for example 10 000 rows per transaction, by
   key range), so locks stay short. Large backfills run outside the deploy, from
   `scripts/`.
3. **Switch:** the application writes both, then reads the new one.
4. **Contract:** drop the old column/table in a later deploy, after the user confirms
   nothing uses it.

## Reviewing a plan

Read the whole `plan.sql` and report to the user:
- every `DROP` (table, column, constraint, index) and why it is expected;
- column type or nullability changes, and what happens to existing rows (`NOT NULL`
  without a default fails on a table with data);
- new indexes on large tables: lock time; prefer `CREATE INDEX CONCURRENTLY` there;
- anything the change did not ask for: drift in the target, or a file missing from the
  project.
