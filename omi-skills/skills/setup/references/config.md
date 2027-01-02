# `.omi/omi-setting.json` (`skills`) and omi-lint rules

## The file

In the workspace folder (the one holding the repos, never a repo root). Other omi modules
keep their own sections in the same file; omi-skills reads and writes only `skills`.

```json
{
  "version": 1,
  "skills": {
    "apps": [
      {"path": "api", "stack": "go", "database": "postgres", "migrations": "migrations",
       "verify": ["go test ./...", {"run": "go test ./legacy/...", "paths": ["legacy"]}]},
      {"path": "web", "stack": "nextjs", "verify": ["npm test"]},
      {"path": "database/shop_db", "stack": "database", "database": "postgres"}
    ],
    "verify": [],
    "ignore": ["web/legacy/**"],
    "mode": "block"
  }
}
```

`field_feedback` (top level, optional): `{"workspace": str, "project_label": bool, "redact": [str]}`.
`workspace` is the framework workspace holding `.omi/board/board.db` (absolute, `/` separators);
without it nothing is reported. `project_label` (default `true`): reports carry the workspace
folder's name as the project. `redact`: words removed from reports (case-insensitive, whole word).
`omi_setup.py field-feedback --workspace W [--no-project-label] [--redact WORD ...]` writes it once.

`constraints` (top level, optional) is a Markdown file path relative to the workspace. Its text
is copied into every task packet as the Project Constraints section. A missing or blank file
stops every squad command that loads the settings; keep it short, since each packet carries it.

`version` is `1` (or absent). A file without `skills` means omi-skills is not opted in.

| Field | Meaning |
|---|---|
| `apps` | The list of apps (required). It may be empty, for a project with no app yet: omi-lint then checks nothing, and once an app exists `detect --write` fills in `apps`, and `verify` only when that list is empty or missing. |
| `apps[].path` | App folder, relative to the project root, `/` separators. Must exist. `.` when the app is the project root; it then skips the other apps' folders. |
| `apps[].stack` | `go`, `python`, `dotnet`, `react`, `nextjs`, `typescript`, `plugin` (a Claude Code plugin repo: no layout rule, Python names only), or `database`. |
| `apps[].database` | `postgres` or `mssql` on a backend with migrations (optional); `postgres` on stack `database` (required: SQL Server database projects are not supported yet). Turns on the database rules. |
| `apps[].migrations` | Backends only. Glob relative to the app. Defaults: `go` → `migrations`, `python` → `alembic/versions`, `dotnet` → `src/*/Migrations`. Files there skip layout/naming checks. For a Go app with a `database`, a Go package may sit in the first folder of the path (`database/embed.go` for `database/scripts/migrations`). |
| `apps[].verify` | Commands run inside the app folder; shown as `cd <path> && <cmd>`. An entry may be `{"run": "<cmd>", "paths": [...]}`: paths are relative to the app; the squad gate runs it only when a changed file is under one of them; omitted = always. An object may also hold `"coverage"`: the coverage file the command writes, relative to the app without `..`, for example `{"run": "go test -coverpkg=./... -coverprofile=coverage.out ./...", "coverage": "coverage.out"}`. Without `-coverpkg`, code run only by another package's tests counts as untested. An object may also hold `"related"` (below). |
| `apps[].lint` | The app's linter commands, in the same two forms as `verify` (`coverage` is refused here). Shown to Claude after the app's `verify` commands. |
| `apps[].layers` | Go only. The app's own layer folders — any folder below the app but `cmd`, for example `contracts` for the event types other services import — and the layers each may import (a layer may always import itself; `cmd/` is the entry, is not listed and may import every layer). Declaring it turns the Go architecture rules on for this app alone, even with `skills.architecture` false, and replaces the feature layout there: a `.go` file under `internal/` in no listed folder is `flat`, an import the table does not allow is `layers`. A broken table is a config error (exit 2), never a silent skip. Example: `{"contracts": [], "internal/domain": [], "internal/app": ["internal/domain"], "internal/store": ["internal/app", "internal/domain"], "internal/api": ["internal/app", "internal/domain"]}`. |
| `apps[].pure_layers` | Go only, optional; needs `layers`. Layers that may not import an I/O package (for example `internal/domain`). |
| `verify` | Commands run from the project root (a root `make test`). Shown to Claude in the always-on conventions; `coverage` is refused here, since the gate reads it from an app's `verify` only. |
| `ignore` | Globs relative to the project root that omi-lint skips (generated code, legacy folders). |
| `architecture` | `true` turns on the architecture rules of each stack (below). `detect` proposes it for a new project (a code app, no feature folder with a file yet); on a project with features it leaves it out and notes it, and `setup` asks. Off, the output is as before. |
| `mode` | `block` (default): the Stop hook blocks a turn with new violations. `warn`: report only. |

Never scanned: `.git`, `node_modules`, `.next`, `dist`, `build`, `out`, `bin`, `obj`,
`.venv`, `venv`, `__pycache__`, `vendor`, `coverage`, `.omi`, `.omi-skills`.

`.omi/state/` holds `baseline.json`, `state.json` and `stop-guard`. The workspace is local,
so no `.gitignore` is written. Legacy `.omi-skills.json` and `.omi-skills/` are still read
until 0.6.0 (the new file wins when both exist); `omi_setup.py migrate` moves them.

## Parallel test commands (`verify`)

`setup` proposes each stack's parallel runner, so the gate's verify finishes in
minutes. Tests must then be independent (`execute` rule).

| Stack | Command | Parallel by |
|---|---|---|
| `python` | `python3 -m pytest -n 10 --dist worksteal -q -p no:cacheprovider` | pytest-xdist per test; needs `pytest` and `pytest-xdist>=3.2` installed |
| `go` | `go test ./...` | packages in parallel; add `t.Parallel()` inside tests |
| `dotnet` | `dotnet test` | xUnit runs in parallel by default; MSTest needs `[assembly: Parallelize]` |
| Node (`react`, `nextjs`, `typescript`) | `node --test` / Jest / Vitest | test files in parallel (the default of each runner) |

A test that must run alone: with xdist, put it in a group and run with
`--dist loadgroup` (`@pytest.mark.xdist_group("name")`); with xUnit, put it in a
`[Collection("name")]`. Mark it, do not retry it until it passes.

## Related test commands (`related`)

Use `related` on an app's `verify` entry when its full suite takes above a minute:

```json
{"run": "python3 -m pytest -q omi-squad/tests",
 "related": {"run": "python3 -m pytest -q {tests}", "match": "omi-squad/tests/**/test_*.py"}}
```

`match` is one glob on paths relative to the app folder (`**` also matches no folder); it knows only
`**`, `*` and `?`, and every other character, `[` too, is literal. `related.run` holds `{tests}` once.
The squad gate replaces `{tests}` with the sorted, quoted paths of
the task's Files and the changed test files that match; when no test matches it runs nothing and
says `no related tests: <command>` in `summary.md`. A folder of tests in Files, or a changed or
deleted non-test file inside a `tests` folder (`conftest.py`, a helper or a fixture), runs the
whole command instead. Go needs no `related`: `go test` caches the packages that did not change.

## Layout (`layout`) and naming (`naming`)

Paths are relative to the app. `tests/`, `test/` and `e2e/` may hold anything but are
still name-checked.

- **`go`** (`.go`): `cmd/<app>/…` and `internal/<feature>/…` (shared code in
  `internal/platform/`). Files `snake_case.go`; packages lowercase without `_`;
  `cmd/` folders may use `-`.
- **`python`** (`.py`): `src/<pkg>/features/<feature>/…`, `src/<pkg>/shared/…`, and
  `src/<pkg>/{__init__,__main__,main,app,config}.py`, plus `alembic/env.py` and a root
  `conftest.py`. Every folder and file `snake_case` (PEP 8).
- **`dotnet`** (`.cs`): `src/<App>/Features/<Feature>/…`, `src/<App>/Shared/…`,
  `src/<App>/Properties/…`, `src/<App>/Program.cs`. Folders and files PascalCase
  (dotted names such as `Shop.Api` are fine); `src/` and `tests/` stay lowercase.
- **`react`** (`.ts .tsx .js .jsx`): `src/features/<feature>/…`, `src/shared/…`,
  `src/components/ui/…` (shadcn), `src/{main,App,index}.tsx`, `src/vite-env.d.ts`, root `*.config.*`,
  `public/…` (any name).
- **`nextjs`**: `app/` (or `src/app/`) holds only route files (`page`, `layout`,
  `loading`, `error`, `not-found`, `route`, `template`, `default`, `global-error`,
  metadata images, `sitemap`, `robots`, `manifest`). Everything else goes in
  `features/<feature>/`, `shared/` or `components/ui/` (optionally under `src/`), plus
  `middleware`, `proxy`, `instrumentation`, root `*.config.*`, `next-env.d.ts`, `public/…` (any name). shadcn: `init`
  always writes `lib/utils.ts`, so after it move that file to `shared/utils.ts` and set
  `aliases.utils` in `components.json` to `@/shared/utils`; `add` then rewrites
  `@/lib/utils` imports to it (shadcn CLI 4.24; its own components import `cn` from the
  `cn` package).
- **`typescript`** (`.ts .tsx .js .jsx`): `src/features/<feature>/…`, `src/shared/…`, `src/entry/…`,
  root `*.config.*`, root `*.d.ts` and `src/*.d.ts`. Folders kebab-case; files camelCase or kebab-case.
- **Web naming** (`react`, `nextjs`): folders kebab-case (route segments such as
  `[id]`, `[...slug]`, `(group)`, `@slot`, `_private` are fine inside `app/`);
  `.tsx/.jsx` components PascalCase, hooks `useThing`, plus `index`/`main`; `.ts/.js`
  modules camelCase or kebab-case. Suffixes `.test`, `.spec`, `.stories`, `.d` are fine.
  Files directly in `components/ui/` may be kebab-case (`dropdown-menu.tsx`), as the
  shadcn CLI writes them.

## Architecture rules (`architecture`)

Run only with `skills.architecture` true, except a Go app with `apps[].layers`: declaring the
table turns the Go rules on for that app alone. Feature folders, per stack: `go` `internal/<feature>`
(not `platform`); `python` `src/<pkg>/features/<feature>`; `react` `src/features/<feature>`;
`nextjs` `features/<feature>` or `src/features/<feature>`; `typescript` `src/features/<feature>`;
`dotnet` `src/<App>/Features/<Feature>` or `Features/<Feature>`.
Rules `layers`, `flat`, `mirror` and `sections` apply per stack inside them; each violation
names the file, the line for an import or a call, and where the code goes.

Linter configs (`go`, `react`, `nextjs`, `typescript`): `<omi-setup> lint --app <path>` needs `skills.architecture` true (else exit 1), then writes `.golangci.yml`
(Go) or `eslint.omi.mjs` and `eslint.config.mjs` (React, Next.js, TypeScript) from `templates/lint/`, each
only when the app has none, and adds `golangci-lint run ./...` or `npx --no-install eslint .`
to the app's `lint` once (the same command in `verify` is moved there; a longer command that only contains the linter stays). An existing config is never changed: the command prints the import
line and the `...omi` entry to add; for Go it prints the template's `linters:` block to merge in
(none when the config already holds both `domain` and `usecase` globs). An eslint 8 style config (`.eslintrc*`, `eslintConfig` in
`package.json`) counts as the app's own: only `eslint.omi.mjs` is written, with a note that eslint 9+
needs an `eslint.config.*`. It installs nothing; it prints the one install command.

Style tokens (`react`, `nextjs`): `<omi-setup> lint --app <path> --tokens <file>` uses `--tokens` to name the app's tokens file, writes `check-tokens.mjs` and adds its command to `apps[].lint` once, with `skills.architecture` off too; no new field is added to `.omi/omi-setting.json`. Every raw style value outside the tokens file then stops the gate, except a line marked `tokens-ok: <reason>`.

## Database projects (stack `database`, PostgreSQL)

A database's `CREATE` files are its source of truth; new projects have no hand-written
migrations. One object per file, file name = object name, deployed with pgschema:

| | |
|---|---|
| Objects | `<schema>/{tables,views,functions,procedures,types,sequences}/<name>.sql` |
| Free folders (any `.sql`) | `security/`, `scripts/` |
| Schema folders, file names | snake_case |
| Entry file | `schema.sql`: `\i` lines written by `omi-lint.py db entry` |
| Docs | `docs/<feature>.md`, `docs/shared.md` |

Rules: `layout` (a `.sql` file elsewhere; two `CREATE TABLE|VIEW|PROCEDURE|FUNCTION|TYPE|SEQUENCE`
in one file), `naming` (schema folder or file name not snake_case; file name ≠ the object it
creates), `db-entry` (`schema.sql` missing or not listing every object file in load order). The table rules below run on the table files, and `db-docs` watches `docs/`.

## Database rules (apps with `database`)

Read from the migration files (a database project's table files): SQL (`CREATE TABLE`, `ALTER TABLE … ADD`), Alembic
(`op.create_table`, `op.add_column`), EF Core (`CreateTable`, `AddColumn`; designer
and snapshot files skipped). Regex-level, not a full parser.

| Rule | Checks | PostgreSQL | MSSQL |
|---|---|---|---|
| `db-name` | Table and column casing; no `ord`, `flg`, `amt`, `tbl`, `mst` | `order_items`, `customer_id` | `OrderItems`, `CustomerId` |
| `db-fk` | A column named like a reference has a real foreign key, or its comment says `not a foreign key: <reason>` | `customer_id … REFERENCES customers(id)` | `CustomerId` + `FOREIGN KEY` |
| `db-table` | Created tables have a primary key and both timestamps | `id`, `created_at`, `updated_at` | `Id`, `CreatedAt`, `UpdatedAt` |
| `db-docs` | A changed migration (or table file) comes with a change in `<app>/docs/database/*.md` (`<app>/docs/*.md` for a database project); each table a changed migration creates must be in an `erDiagram` there | | |

`db-docs` compares file hashes with the last accepted state in `.omi/state/state.json`.
The first run only records the state. The docs must change in the same check window as
the migration (the same turn, for the Stop hook): a docs-only edit is recorded at once and
does not cover a later migration.

## Output and exit codes

`<path>:<line>: [<rule>] <problem> → <fix>`, then a summary line. Exit `0` when there
are no new violations (or with `--warn` / `mode: warn`), `1` when there are new ones,
`2` when the config is invalid. `--json` prints `{"new": [...], "baselined": N}`.
`--summary` prints the count of new violations per rule, with up to three examples each.
`--write-baseline` accepts everything currently reported. An open `db-docs` gap is accepted
by recording today's migrations and docs as in step, not as a baseline key, so a later edit
to the same migration is still checked. It is the only command that
writes `baseline.json`: a check never removes keys, so a file that is only absent for
now (another branch) keeps its entry. Re-run it after fixing baselined violations, or a
fixed one that comes back passes silently.
