# omi-lint

The rules of `omi-check` in their own plugin: layout, naming, architecture layers and database
conventions for Go, Python, React, Next.js, .NET and TypeScript apps and PostgreSQL database projects,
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
python omi-lint/scripts/omi-lint.py check [--root DIR] [--warn] [--json] [--summary] [--write-baseline] [--plan PATH] [--task FILE]
python omi-lint/scripts/omi-lint.py untested --task FILE --app PATH --coverage FILE [--root DIR] [--json]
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
- `check --task FILE` judges the committed change of `<root>/<task.repo>` against a `lint.json`
  task file, after the tree's lines: files outside the task's Files (`scope`), lost tests,
  assertions, comments or `shortcut:` markers, duplicate or hidden tests, added test files
  no verify command runs, and `Proof:` lines of the report that do not name a real file and
  a real test (`proof`). Rules on a change always block, in every `skills.mode`. A `Proof:`
  line has the form `Proof: <file>:<line>[-<line>][,<line>...] <change> -> <test> failed`:
  one line may hold more than one proof (`3,7-9`): every named line exists in the file at HEAD,
  every test named after `->` exists at HEAD
  (free-text test names are never called missing for `.js`, `.jsx`, `.mjs`, `.cjs`, `.ts`,
  `.tsx`, `.mts`, `.cts` or `.vue` files), and one line may hold more than one proof. The path
  is tried as written, then without `<task.repo>/` or its last folder; it must name a file
  changed by the branch, or an unchanged file at HEAD when the change touches a test file
  (a task that adds only tests proves on production code). `Proof: none (<reason>)` names
  nothing. `allow: proof` turns the rule off, as does a report file that is not there;
  `omi-check.py --task` never judges the report. A `Ruling: <path> <reason>` line of the report
  (also after `Rulings: `) excuses a file outside Files: omi-lint prints it with
  `(explained by a Ruling line)` and exits 0, but it stays in `"change"` so the squad gate
  still stops for main on it. `Ruling: comment <path> <reason>` excuses a lost comment and
  removes it from `"change"`. Lost tests, assertions and `shortcut:` markers are never
  excused. Both kinds of excused violation appear in the JSON key `"ruled"`; the exit code is 1
  only for violations not in `"ruled"`. `linters` runs the project's own commands (`apps[].lint`): each
  one of an app of the repo that the change touches, or, when it has `paths`, that changes under
  one of them; a path under two apps belongs to the deepest one. The command runs in the app's
  folder, its output goes to stderr, and an exit other than 0 is a violation. Only
  `omi-lint.py check --task` runs them, after the other rules.
- Beside `"clean"`, `check --task FILE` JSON carries `"unproven"`: the new `if`/`elif` refusal or
  `except` branches of changed Python files (not test files) that no `Proof:` line covers, as
  `{"rule": "unproven-branch", "path", "line", "problem", "fix"}` dicts. They are not in `"change"`,
  are not counted and never change the exit code; in text form each prints with `(not refused)` at
  the end. `omi-check.py --task` prints none of it.
- `untested` names the lines the committed change adds and no test runs (`untested-lines`), from
  the coverage file a test command wrote: a Go coverprofile or lcov. `--app` is the app's
  workspace-relative path; only its changed files that are not tests are looked at, and a line the
  coverage file does not name is no finding. It is a report: it exits 0 with or without findings,
  and 2 when a file cannot be read or is of another form. `--json` prints `{"untested": [...]}`.
- `plan PATH` checks a plan's `Create:` paths against the layout (the old `--plan PATH` job;
  `--repo .`, `--repo ./` or an empty repo counts as no repo). It prints one line per finding
  (`Task <n>: <path>: <problem> → <fix>`) and exits 1 when there is one. It also prints on
  stdout `warning: architecture rules off: layers, flat files and mirrored tests are not checked
  (skills.architecture)` when `skills.architecture` is false and a non-database app has no
  `layers`, and `warning: outside every app of skills.apps, not checked: <path>, ...; register the
  app with the setup skill first` for created code paths outside every registered app; neither
  warning changes the exit code. Without `.omi/omi-setting.json` it prints `architecture rules off`
  and exits 0.
- `baseline` accepts all current violations (the old `--write-baseline`).
- `db docs` prints the Mermaid erDiagram of a project's database.
- `db entry` writes a PostgreSQL database project's `schema.sql` in load order.
- `db plan-check` flags risky statements in a generated deploy script.

`lint.json` (written by omi-squad next to the task packet) holds one key per field of the task:
`repo` (the repo folder, workspace-relative), `base` (the base branch), `files` (the paths the
change may touch; an entry ending in `/` covers everything below it), `auto_files` (paths only
listed automatically, reported back instead of refused), `allow` (`tests`, `comments` and/or
`proof`, turning the lost-test/comment/proof rules off), `excused` (files a finding told the
engineer to fix), `test_commands` (a list of `{"app": ..., "command": ...}` verify commands) and
`report` (the report file's path). With `--task --json` the payload adds `"change"` (the change's
violations), `"ruled"` (the violations a `Ruling:` line explains, empty for `omi-check.py`),
`"auto_scope"`, `"mode"` and `"clean"`: `{"group", "checks"}` for each rule group
(`architecture`, `layout`, `database`, `scope`, `losses`, `tests`, `proof`, `linters`) that ran
without a new violation. Its `"off"` names the groups that did not run: `architecture`, `proof`
(no report) and `linters` (no touched app has a command); the text form prints `proof: off` and
`linters: off`. `architecture`, when the settings turn it on, goes by the touched apps other than
`database` ones: none, and it is in neither list; all of stack `plugin`, `python`, `go`, `react`,
`nextjs` or `typescript`, and it ran; any other stack among them, and it is off (printed as `architecture: off`). `database` runs only when an app has a database, and `losses`, `tests` and `proof`
are in neither list when `allow` turns them or a part of them off. Without `--task` the JSON is
exactly `new` and `baselined` (plus `"off"` when the architecture group is off). Uncommitted files
are not judged: stderr carries `omi-lint: <n> uncommitted file(s) not checked: commit first`.
`--task` cannot be combined with `--plan`, `--write-baseline` or `--summary`.

The old scripts still work with the same arguments, output and exit codes:
`omi-check.py`, `omi_db_docs.py`, `omi_db_entry.py` and `omi_db_plan_check.py` in `scripts/`.

The Stop hook runs the check when a turn ends and blocks once per distinct set of new violations.
