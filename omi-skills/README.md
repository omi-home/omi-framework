# omi-skills

One Claude Code plugin with exactly one skill per job (clarify, plan, execute, debug, write lean code, review, handle review feedback, audit, backend code, database design, UI design, browser testing, commit messages, terse replies, project setup). Install it per project, never globally.

In a workspace that opts in with `.omi/omi-setting.json` (section `skills`), it also loads a short set of always-on conventions at session start and runs omi-lint (layout, naming, database rules) at the end of every turn. Projects without that file see only the skills.

## Skills

Inside Claude Code the skills are namespaced: `/omi-skills:plan`, `/omi-skills:review quick`, …

| Skill | Job | Not for (use instead) |
|---|---|---|
| `brainstorm` | Clarify what to build and why; approaches; approved design doc in `docs/specs/` | writing the plan (`plan`), small clear changes (`lean`) |
| `plan` | Task-by-task implementation plan in `docs/plans/` | unclear intent (`brainstorm`), carrying it out (`execute`) |
| `execute` | Carry out a plan: test first, tick checkboxes, verify before "done" | bug causes (`debug`), reviewing (`review`) |
| `debug` | Root cause before any fix, then fix with a reproducing test | new features (`execute`), reviews (`review`) |
| `lean` | Smallest complete code change; `lite` / `full` / `ultra` | reviewing (`review`), multi-step plans (`execute`) |
| `review` | Review one change, lists findings only; `quick` = one line per finding | fixing (`debug` / `execute`), whole repo (`audit`) |
| `review-feedback` | Weigh and act on review comments you received | reviewing yourself (`review`) |
| `audit` | Audit a repo or folder; `debt` = ledger of `shortcut:` comments | a single change (`review`) |
| `backend` | Go / Python / .NET / TypeScript code by feature: handler, service, repository; wiring, config, errors, data access, tests | schema (`database`), UI (`ui-design`) |
| `database` | PostgreSQL database project (one `CREATE` per file), legacy migrations, deploy plan review, `docs/` erDiagram | queries in app code (`backend`) |
| `ui-design` | UI/UX design with a searchable local database (needs Python 3); React/Next.js layout | backend code (`backend`), browser tests (`e2e`) |
| `e2e` | Drive a browser with playwright-cli (`npm i -g @playwright/cli@0.1.25`) | UI look (`ui-design`), unit tests (`execute`) |
| `commit` | Conventional Commits message, follows your attribution rules | reviewing the change (`review`) |
| `brief` | Terse replies for the rest of the session; manual only (`/omi-skills:brief`) | — |
| `framework-feedback` | File a gap in omi-framework itself (wrong skill guidance, framework-caused stop, omi-lint false positive) as a sanitized report | the project's own bugs |
| `setup` | Opt a project in: write `.omi/omi-setting.json`, baseline, skill isolation (`isolation`) | feature code (`lean` / `execute`) |

## Install (project scope)

From the workspace root (the folder that contains `omi-framework/`):

```bash
claude plugin marketplace add ./omi-framework
claude plugin install omi-skills@omi-framework --scope project
claude plugin install omi-lint@omi-framework --scope project
```

This writes `enabledPlugins["omi-skills@omi-framework"] = true` into the project's `.claude/settings.json`. Start a new session to load the skills.

## Update / uninstall

```bash
claude plugin marketplace update omi-framework   # after editing the plugin
claude plugin uninstall omi-skills@omi-framework --scope project
claude plugin marketplace remove omi-framework
```

## Project config

Run `/omi-skills:setup` in the workspace folder that holds your repos (never a repo root: setup refuses one). It writes the `skills` section of `.omi/omi-setting.json` (apps, stacks, databases, verify commands, ignores, `block`/`warn` mode); the fields and every rule are in `skills/setup/references/config.md`. A PostgreSQL database can be its own app (`"stack": "database", "database": "postgres"`, at `database/<db_name>/`): one `CREATE` per file is the source of truth, deployed through a reviewed pgschema plan, no hand-written migrations. SQL Server database projects are not supported yet; SQL Server migrations still are. `setup` can scaffold an empty skeleton per stack from `templates/`. `.omi/state/baseline.json` holds accepted legacy violations. A legacy `.omi-skills.json` is still read in 0.5.x; `omi_setup.py migrate` moves it.

## Hooks

Both hooks do nothing in a project without a `skills` section in `.omi/omi-setting.json` (or a legacy `.omi-skills.json`).

- `SessionStart`: prints `core/core.md` (≈ 400 tokens) with the project's stacks, verify commands and the omi-lint command.
- `Stop`: runs omi-lint (the omi-lint plugin's Stop hook). New violations block the end of the turn once, with the list; the same set does not block again (the user decides), a changed set does. `mode: warn` only shows a message.

Hooks run `python`, or `python3` where there is no `python` (macOS, most Linux); it must be Python 3.11+ on `PATH`.

## omi-lint

The rules live in the `omi-lint` plugin (`omi-lint/README.md`); omi-skills keeps thin wrappers
of the old script names, so an existing call keeps working. The one command is:

```bash
python <omi-lint>/scripts/omi-lint.py check --root <project> [--warn] [--json] [--summary] [--write-baseline]
python <omi-lint>/scripts/omi-lint.py plan PATH [--root DIR] [--repo PATH] [--tasks N,N,...]
python <omi-lint>/scripts/omi-lint.py baseline [--root DIR]
python <omi-lint>/scripts/omi-lint.py db docs|entry|plan-check ...
```

`check` in text form ends with `architecture: off (skills.architecture)` when that group is
off; `--json` then carries `"off": ["architecture"]`. The old wrapper prints neither.

Exit `0`: no new violations (or `--warn` / `mode: warn`). `1`: new violations. `2`: invalid config (`.omi/omi-setting.json` or legacy `.omi-skills.json`). Rules: `layout`, `naming`, `db-name`, `db-fk`, `db-table`, `db-docs`, `db-entry`.

## Script first

Any step a script can do runs as a script, not as model work: it costs no quota and gives the same answer every time. The model runs the script, shows its output, and keeps only the judgement (what to accept, what to fix, what a finding means). A new skill follows the same rule: if a step is reading, counting, matching or merging files, write a script under `scripts/` with a test, and have the skill call it.

| Script | Used by | Does |
|---|---|---|
| `omi-lint.py` (omi-lint plugin) | SessionStart, `setup` | layout, naming and database rules; `check --summary` counts per rule; the wrapper `scripts/omi-check.py` still works |
| `scripts/omi_setup.py detect` | `setup` | finds apps, stacks, databases, migrations, verify commands; proposes (`--write`: writes) the `skills` section of `.omi/omi-setting.json` |
| `scripts/omi_setup.py migrate` | `setup` | moves a legacy `.omi-skills.json` and `.omi-skills/` into `.omi/omi-setting.json` and `.omi/state/` |
| `scripts/omi_setup.py isolation` | `setup isolation` | lists skills from other sources and flags overlaps with omi jobs; `--apply <id> ...` turns them off in `.claude/settings.json` |
| `scripts/omi_setup.py scaffold` | `setup` | copies `templates/<stack>/` into an app; never overwrites a file |
| `omi-lint.py db docs` | `database` | prints the Mermaid `erDiagram` from table files or migrations (`--tables`, `--list`); the wrapper `scripts/omi_db_docs.py` still works |
| `omi-lint.py db entry` | `database` | writes a PostgreSQL project's `schema.sql` in load order (`--check`); the wrapper `scripts/omi_db_entry.py` still works |
| `omi-lint.py db plan-check` | `database` | flags drops and type changes in a deploy plan before a person approves it; the wrapper `scripts/omi_db_plan_check.py` still works |
| `scripts/omi_debt.py` | `audit debt` | builds the `shortcut:` ledger (`--marker`, `--blame`, `--out`) |
| `skills/ui-design/scripts/search.py` | `ui-design` | searches the local design database |
| `skills/ui-design/scripts/detect_stack.py` | `ui-design` | detects the UI stack for `search.py --stack` |

## Verified

Verified 2026-12-03 (fresh session in omi-framework-workspace): 11/12 `omi-skills:*` visible to the model (`brief` is hidden by design via `disable-model-invocation`; `/omi-skills:brief` works); retired project skills: none left; overlapping skills from other sources: none exposed in the session (`superpowers@synced` from the claude.ai account is disabled at project scope via `enabledPlugins` in `.claude/settings.json`; marketplace copies of superpowers / ponytail / taste-skill disabled at project scope); routing of six sample requests: correct.

Verified 2026-12-03, phase 2a (v0.2.0, fresh session, workspace configured with `sandbox/api` as Go + PostgreSQL): (a) the SessionStart conventions loaded: Claude named the stack, the empty verify list and the omi-check command; (b) creating `sandbox/api/helpers.go` was blocked once by the Stop hook (`[layout] outside the feature layout`), and Claude then asked whether to move it or baseline it, with no block loop; (c) `permissions.deny: ["Skill(<name>)"]` stops Claude from invoking the skill, but a user-typed `/<name>` still runs it, and the skill stays in the listed skills; (d) the `/context` Skills total was ~2.8k tokens, matching omi-skills' projected ~2.77k, so no extra skill set was exposed (names were not listed).

Verified 2026-12-04 (v0.3.3, in the development session, not yet in a fresh one): 52/52 tests pass; omi-check OK on the workspace. `omi_setup.py detect` and `isolation` were run read-only on two real projects: the workspace (no app found, since `sandbox/api` has no `go.mod`; no overlapping skills left) and a React project with superpowers, ponytail, taste-skill and a project skill installed (stack, `npm test` and all four overlaps found). `omi_debt.py` was checked with and without git. The SKILL.md bodies went from ~113 KB to ~74 KB in total (e2e, debug, brainstorm, execute, review-feedback, plan, ui-design trimmed; details moved to `references/`). Not yet checked in a fresh session: the trimmed skills' behaviour, `brainstorm` asking one question per message with a recommendation, and the `/context` Skills total after the description changes to `review` and `audit`.

Verified 2026-12-04, review round (v0.3.4, in the development session, not yet in a fresh one): two independent reviewers checked the v0.3.3 change, one comparing each trimmed skill with its pre-trim text, one reviewing the new scripts with reproduced inputs. All 13 findings were fixed, plus most smaller ones. The fixes covered: settings.json text loss on `--apply`, `ui-design --force` also overwriting page files, debug phase gating, brainstorm's correction invite vs. one question, e2e PR-attachment trigger, `settings.local.json` precedence, "Not for:" overlap matches, `node_modules`/`.tox` walks, Flask-Migrate layout, non-ASCII paths in `omi_debt`, and paths with spaces. 57/57 tests pass, with a test for each script fix; omi-check OK. Re-run read-only on the workspace, the React project and this repo: same overlaps found, and the ledger now reads `;` as the separator. SKILL.md bodies total ~76 KB. Known limits: `omi_debt` still lists `shortcut:` text inside test fixtures (the `audit` skill drops such rows by hand); synced claude.ai plugins are read from an internal folder layout that may change. Still not checked in a fresh session: the same items as above.

Verified 2026-12-04 (v0.3.4 fresh session; fixes in v0.3.5): (a) `claude -p` in the workspace: `/omi-skills:brainstorm` read the code, then asked exactly one question with its recommended answer and reason, in the user's language; `/context` Skills total ~2.6k tokens, of which the 12 visible `omi-skills:*` skills take ~110 each and the rest are Claude Code built-ins, so no other skill set is exposed. (b) Linux (WSL Ubuntu 24.04, no macOS available): 57/57 tests passed, but the hooks.json commands called `python`, which Ubuntu and macOS lack, so both hooks failed silently. v0.3.5 runs `python` or else `python3`, and SessionStart now names the interpreter that runs it in the omi-check command; a new test runs the hooks.json commands through `sh` with only `python3` on PATH (fails on v0.3.4, passes now); 58/58 pass on Windows and Linux. (c) shadcn CLI 4.24 (Vite, `init -b radix -p nova`): `init` always writes `src/lib/utils.ts` (now only `export { cn } from "cn"`; its own components import the `cn` package); after moving it to `src/shared/utils.ts` and setting `aliases.utils` to `@/shared/utils`, `add` rewrote a registry item's `@/lib/utils` import to `@/shared/utils`, `tsc` passed and omi-check was clean (it flags `src/lib/utils.ts` before the move). `setup/references/config.md` now says to move the file after `init`. (d) The TypeScript in `skills/debug/references/condition-based-waiting*` passes `tsc --strict` (with stub types; the before/after snippet's two halves checked as separate scopes).

Verified 2026-12-04 (v0.4.0, fresh `claude -p` sessions in the workspace, `sandbox/api` as Go + PostgreSQL with migrations): routing of four requests: "add a sign-up endpoint to sandbox/api" → `backend`; "design the orders and order items tables" → `database` (migrations plus `docs/database/`, since the app keeps migrations); "build an orders list page in Next.js" → `ui-design` as the main skill, after `brainstorm` and `setup` because no Next.js app exists yet; "fix the failing login test" → `debug`. `/context`: 14 `omi-skills:*` skills listed (`brief` hidden by design), ~110 tokens each, Skills total ~2.8k. 103/103 tests pass; omi-check OK. Not yet checked: the code samples in the `backend` references and in `react-nextjs-layout.md` have not been compiled; macOS still untested.

Verified 2026-12-04 (v0.4.1, reference code samples): each reference's layout was built as a real project around its snippets, copied verbatim. Go 1.27: `sqlc.yaml` as written generates from `../database/shop_db/public/tables`, and `go vet`, `go test` and gofmt pass. Python 3.14 + FastAPI 0.165 + SQLAlchemy 2.1: `main.py` as written, pytest passes with `dependency_overrides`. .NET 11: `Program.cs` as written (plus `using` lines) builds and passes a `WebApplicationFactory<Program>` test; the `dotnet ef dbcontext scaffold` command ran against a temporary PostgreSQL 17. Next.js 16.5: the tree and `app/orders/page.tsx` as written pass `tsc` and `next build`; shadcn 4.24.1 `init`, then the move to `@/shared/utils`, then `add` all work on Next.js too. omi-check is clean on all four apps plus a database project. Fixed after these runs: omi-check flagged sqlc's generated `queries.sql.go` (`<name>.sql.go` is now accepted); the scaffold command needed `Microsoft.EntityFrameworkCore.Design`, the local `dotnet-ef` tool and `--no-onconfiguring` (without it the generated `OnConfiguring` clashes with `AddDbContext` and test providers); SQLAlchemy's defaults map to `integer` / `timestamp`, not `bigint` / `timestamptz` (python.md now names the types); the Go `main` used `os.Exit` after `defer` and was not gofmt'd (now `run() error`). The React (Vite) tree has no snippet of its own; its shadcn steps were checked in v0.3.5.

Verified 2026-12-04 (v0.5.0, installed from the marketplace in the workspace): `omi_setup.py migrate` moved `.omi-skills.json` into `.omi/omi-setting.json` (section `skills`) and `.omi-skills/state.json` into `.omi/state/`, then removed `.omi-skills/`; omi-check OK. A fresh `claude -p` session quoted `Project: sandbox/api/ (go, postgres)` and the omi-check command with `--root` on the workspace, with no deprecation line. 124/124 tests pass. A `migrate` dry run on a copy, then a second run ("nothing to migrate", exit 1) and a run at a repo root (exit 2) behaved as designed.

## Develop

Lint the skills and test omi-check and the hooks (from `omi-framework/`):

```bash
python -m unittest discover -s omi-skills/tests -v
python -m unittest discover -s omi-lint/tests -v
```

Credits and licenses of the source projects: see `NOTICE`.
