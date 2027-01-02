---
name: setup
description: >
  Use to opt a project into omi-skills or change how it is set up: detect its apps and
  stacks, write `.omi/omi-setting.json`, create the folder skeleton (including a database
  project), accept existing violations as the omi-lint baseline, and check which skills from other sources are still visible (`isolation`). Also when
  the user asks why omi-lint or the always-on conventions are not running.
  Not for: writing feature code (use `lean` or `execute`), reviewing a change (`review`),
  auditing code quality (`audit`), or fixing a failing check's root cause (`debug`).
  Từ khoá: cài đặt dự án, khởi tạo dự án, cấu hình omi, omi-lint, baseline, cô lập skill,
  tắt skill trùng.
argument-hint: "[isolation]"
---

# Setup

Opt this project into omi-skills, or adjust it. With the argument `isolation`, run
only the isolation check (step 6).

`<omi-lint>` below means `python "<omi-lint-dir>/scripts/omi-lint.py" check --root "<project-root>"`,
where `<omi-lint-dir>` is the located omi-lint plugin (the path session start prints): `OMI_LINT_DIR`
when set, else the `omi-lint` folder beside this omi-skills checkout, else the `installPath` of
`omi-lint@omi-framework` in `~/.claude/plugins/installed_plugins.json` whose `projectPath` is
`<project-root>`. Without omi-lint nothing checks the conventions; install it with
`claude plugin install omi-lint@omi-framework --scope project`.
`<omi-setup>` means `python "<skill-dir>/../../scripts/omi_setup.py"` with `--root "<project-root>"`
after its command. The project root is the folder Claude Code was opened in.

The scripts do the reading, counting and writing. Do not redo their work by reading
files yourself: run them, show their output, and ask the user. Read project files only
for what a script reports it could not decide (a `note:` line).

## 1. Read what exists

If `.omi/omi-setting.json` has a `skills` section, show it; ask what should change, then
go to step 3 with the edits. If a legacy `.omi-skills.json` exists instead, offer
`<omi-setup> migrate` (moves it and its state into `.omi/`) and run it once the user agrees. Read [references/config.md](references/config.md) for the fields,
defaults and rules before writing anything.

## 2. Detect apps

Run `<omi-setup> detect`. It finds each app folder and its stack from the files that prove
it (`go.mod`; `pyproject.toml`, `requirements.txt`, `setup.py`; `*.csproj`, `*.sln`;
`package.json` with `next`, `react` or `typescript`, or a `tsconfig.json` without `next`/`react`;
`database/<name>/` holding `*/tables/*.sql` as a
PostgreSQL database project), the database from the drivers in the dependency
files, a migrations folder that is not the stack's default, and verify commands (a root
`Makefile` `test` target, else the stack's parallel test command (references/config.md) for apps that have tests, else the
`test` script of `package.json`, each run inside its app folder). It prints the proposed config and `note:` lines for what
it left out or could not decide.

## 3. Write the config

If the project root holds `.git`, stop: omi-framework installs in the workspace folder that
holds the repos; tell the user to open Claude Code there (the script refuses with exit 2).
Show the proposed `skills` section and the notes, and ask before writing. Resolve each
note with the user (or by reading the one file it names). When the user accepts the
proposal unchanged, run `<omi-setup> detect --write`; it adds the section to
`.omi/omi-setting.json`, keeps other sections, and never overwrites a `skills` section
that lists apps. Otherwise write the edited section yourself.

An empty project (no app detected) gets the section with `"apps": []`, and the always-on
conventions load from then on. Once the first app exists, run `<omi-setup> detect --write`
again: it fills in `apps`, fills in `verify` only when the section's list is empty or missing,
and keeps the rest of the section.

A note `architecture rules are off: the project has features already; ask whether to turn
them on` means the project is not new: ask. On yes, set `"architecture": true` in the
section; step 5's baseline then takes the violations present. (A new project's proposal
already carries `"architecture": true`.)

Then ask once whether to report omi-framework gaps found while working here. If yes, ask for the
framework workspace (the folder with `.omi/board/board.db`), whether reports may carry this
project's name, and any words to redact, then run
`<omi-setup> field-feedback --workspace <path> [--no-project-label] [--redact <word> ...]`.
If no, write nothing.

## 4. Skeleton

For each app whose layout folders are missing (a new project, or a database the project
uses but keeps no database project for), offer the skeleton; ask before running anything.
- A new code app runs its own generator first (`go mod init`, `uv init`, `dotnet new web`,
  `npm create vite@latest`, `npx create-next-app@latest`), then
  `<omi-setup> scaffold --app <path> --stack <stack>`.
- A PostgreSQL database without a database project: propose `database/<db_name>/` (ask
  the name) as a new app `{"path": "database/<db_name>", "stack": "database", "database":
  "postgres"}`, add it to the config, then `<omi-setup> scaffold --app database/<db_name>
  --stack database --database postgres`. The `database` skill moves the schema into it.
  SQL Server has no database project yet: keep its migrations.
- `scaffold` never overwrites a file and prints what it created. Never move existing files. When a Go project already has another layout, offer to write its `layers` table and do not move its files; `scaffold` and `lint` refuse an app with `layers` and write nothing there.
- For each `go`, `react`, `nextjs` or `typescript` app, offer `<omi-setup> lint --app <path>`: it needs `"architecture": true` (else it
  refuses, exit 1), writes the
  linter config the app lacks and adds the lint command to its `lint`, moving it there when `verify` holds it. An existing config
  stays as it is; show the user the lines it prints to add (for Go, the `linters:` block to merge into
  its own golangci config, unless that already holds both `domain` and `usecase` globs). It installs nothing: tell the
  user the install command it prints.
- For a `react` or `nextjs` app that has a tokens file, or after the first task that makes one,
  offer `<omi-setup> lint --app <path> --tokens <file>`: `--tokens` names that tokens file
  relative to the app and writes the style check into the app, adding its command to `lint` once,
  even with `architecture` off. Every style value outside that tokens file then stops the gate;
  the exception is one line marked `tokens-ok: <reason>`. In a project with omi-squad the command
  counts only when the main session runs it: the settings file of an engineer is a copy.

## 5. Baseline

Run `<omi-lint> --summary --warn`. It prints the count of violations per rule with up to
three examples each. If there are any:
- Show that output.
- Ask whether to accept them as the baseline (`omi-lint.py baseline` of the located plugin, or
  `<omi-lint> --write-baseline`). New
  violations are still reported. The baseline changes only when `baseline` runs
  again, so re-run it after fixing baselined violations, or a fixed one that comes back
  passes silently.
- Offer the moves and renames that would fix them, as a list. Never move or rename
  files unasked: imports, routes and tooling may depend on the paths.

A new empty project needs no baseline.

## 6. Isolation

Only omi-skills should answer for its jobs in this project.
1. Run `<omi-setup> isolation`. It lists the plugins enabled for this project (from
   `installed_plugins.json` and the `enabledPlugins` of the user, project and local
   settings),
   the personal (`~/.claude/skills`) and project (`.claude/skills`) skills not yet denied,
   and flags each one whose name or description matches an omi job (the "Not for:" part
   of a description is ignored).
2. The flags are a keyword match: show them, and let the user confirm or correct them.
   Enabled `@synced` plugins (from the claude.ai account) are read from their local copy
   when one exists; for a `note:` saying one was not found, compare with the skill list
   of this session.
3. Apply only what the user confirms: `<omi-setup> isolation --apply <id> ...`, where an id
   is a plugin (`name@marketplace`, set to `false` in `enabledPlugins`) or a standalone
   skill name (added as `Skill(<name>)` to `permissions.deny`). It merges into
   `<project-root>/.claude/settings.json` and keeps every other key; a plugin that
   `settings.local.json` turns on is turned off there too. It refuses to touch a settings
   file that is not valid UTF-8 JSON: tell the user to fix that file first.
4. Tell the user that a deny rule stops Claude from invoking the skill, but the skill is
   still listed and the user can still run it by typing `/<name>`; to remove it
   completely, move the skill folder out of `.claude/skills` or `~/.claude/skills`.

## 7. Finish

Tell the user to start a new session in this project: the always-on conventions load
at session start, and the Stop hook runs omi-lint at the end of every turn.
