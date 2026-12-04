---
name: setup
description: >
  Use to opt a project into omi-skills or change how it is set up: detect its apps and
  stacks, write `.omi-skills.json`, accept existing violations as the omi-check baseline,
  and check which skills from other sources are still visible (`isolation`). Also when
  the user asks why omi-check or the always-on conventions are not running.
  Not for: writing feature code (use `lean` or `execute`), reviewing a change (`review`),
  auditing code quality (`audit`), or fixing a failing check's root cause (`debug`).
  Từ khoá: cài đặt dự án, khởi tạo dự án, cấu hình omi, omi-check, baseline, cô lập skill,
  tắt skill trùng.
argument-hint: "[isolation]"
---

# Setup

Opt this project into omi-skills, or adjust it. With the argument `isolation`, run
only the isolation check (step 5).

`<omi-check>` below means `python "<skill-dir>/../../scripts/omi-check.py" --root "<project-root>"`.
The project root is the folder Claude Code was opened in.

## 1. Read what exists

If `.omi-skills.json` exists, read it and show it; ask what should change, then go to
step 3 with the edits. Read [references/config.md](references/config.md) for the fields,
defaults and rules before writing anything.

## 2. Detect apps

Find each app folder and its stack. Do not guess from folder names alone:

| Evidence | Stack |
|---|---|
| `go.mod` | `go` |
| `pyproject.toml`, `requirements.txt`, `setup.py` | `python` |
| `*.csproj`, `*.sln` | `dotnet` |
| `package.json` with `next` in dependencies | `nextjs` |
| `package.json` with `react` and no `next` | `react` |

Database for a backend app: drivers (`pgx`, `lib/pq`, `psycopg`, `asyncpg`, `Npgsql`
→ `postgres`; `go-mssqldb`, `pyodbc`/`mssql`, `Microsoft.Data.SqlClient`,
`EntityFrameworkCore.SqlServer` → `mssql`), connection strings, or the migration tool's
config. Migrations folder: the tool's default unless the project uses another one.
Verify commands: what the project already runs (`go test ./...`, `pytest`,
`dotnet test`, `npm test`), taken from its scripts or CI, not invented.

## 3. Write the config

Show the proposed `.omi-skills.json` and ask before writing it. A folder that matches
no supported stack is left out; say so.

## 4. Baseline

Run `<omi-check> --json`. If it reports violations in existing code:
- Show the count per rule and a few examples.
- Ask whether to accept them as the baseline (`<omi-check> --write-baseline`). New
  violations are still reported. The baseline changes only when `--write-baseline` runs
  again, so re-run it after fixing baselined violations, or a fixed one that comes back
  passes silently.
- Offer the moves and renames that would fix them, as a list. Never move or rename
  files unasked: imports, routes and tooling may depend on the paths.

A new empty project needs no baseline.

## 5. Isolation

Only omi-skills should answer for its jobs in this project.
1. From the skill list available in this session, list every skill that is neither
   `omi-skills:*` nor built into Claude Code. For each give its source: personal
   (`~/.claude/skills`), project (`.claude/skills`), a plugin (`name@marketplace`), or a
   plugin synced from the claude.ai account (`name@synced`).
2. Mark the ones that do the same job as an omi skill (planning, reviewing, debugging,
   TDD, terse replies, UI design, browser testing, commit messages…). Others may stay.
3. Propose, in `<project-root>/.claude/settings.json`:
   - a plugin: `"enabledPlugins": {"<name@marketplace>": false}`;
   - a standalone skill: `"permissions": {"deny": ["Skill(<name>)"]}`.
4. Apply only what the user confirms, merging into the existing JSON (keep every other
   key). Tell the user that a deny rule stops Claude from invoking the skill, but the
   skill is still listed and the user can still run it by typing `/<name>`; to remove
   it completely, move the skill folder out of `.claude/skills` or `~/.claude/skills`.

## 6. Finish

Tell the user to start a new session in this project: the always-on conventions load
at session start, and the Stop hook runs omi-check at the end of every turn.
