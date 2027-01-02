---
name: squad
description: >
  Use when running an approved plan's tasks with omi-squad: start the tasks in Docker, follow
  them to merge, answer an engineer's question, send review findings back as a fix, see what runs
  and what it costs, or clean up what the squad left in Docker.
  Not for: writing the plan (use `plan`), importing it or tracking items (use `board`), or
  writing code yourself (main never does; an engineer does).
  Từ khoá: squad, chạy task, giao việc, engineer, reviewer, docker, chạy plan, sửa lại, merge,
  chi phí token, dọn docker.
---

`<omi-squad>` below means `python "<skill-dir>/../../scripts/omi_squad.py" --root "<workspace>"`,
where `<skill-dir>` is this skill's base directory and `<workspace>` the folder holding `.omi/`.
Every command takes `--json`. Exit codes: `0` done, `1` your mistake (one line says what),
`2` bad root or config, `3` Docker, hub, harness or board unavailable, `10` stopped where you
must decide.

**Never edit code in a repo, never resolve a conflict, never open `board.db`.** The scripts do
everything deterministic; you read their stop lines and decide.

## Once per workspace

`<omi-squad> setup`: writes `.claude/AGENTS.md` (main's role) if missing, denies the engineer and reviewer skills to this
session, adds the `squad` section of `.omi/omi-setting.json` with defaults. Needs Docker Desktop and the
`CLAUDE_CODE_OAUTH_TOKEN` environment variable (from `claude setup-token`); a missing one stops with the command that fixes it.

## Running a plan

0. Before approval, draft the plan, then `<omi-squad> review-draft docs/plans/<plan>.md --repo <repo>` **in the background**. It runs `files-check` and `omi-lint.py plan` first; fix or reject each finding, one line per finding in an answers file (`<number>: fixed` or `<number>: rejected: <reason>`), then run it again with `--answers <file>`.
1. The user approved the plan, you ran `omi_board.py doc approve docs/plans/<plan>.md`, and imported it with the `board` skill. Designs are approved the same way: `omi_board.py doc approve docs/design/<feature>`.
2. `<omi-squad> init docs/plans/<plan>.md`: refuses a plan not approved or changed since its approval (`doc diff`, ask the user, `doc approve` again), and one whose Files miss a test (add it, or mark `- Unaffected: \`path\` (reason)`; `doc approve` again); checks Docker and git, pushes `develop` to the hub, marks the tasks ready. Each repo needs a `develop` branch. A task whose design is not approved, or changed since, is refused at dispatch the same way. After `import-plan` adds tasks to a started plan, run `init docs/plans/<plan>.md` again: the new tasks come in without a stage until `init` checks them and marks them ready.
3. `<omi-squad> next [--plan docs/plans/<plan>.md]`: ready tasks (dependencies done, files free) with the level each runs at (the task's `**Level:**`, else its risk). Medium and high risk tasks are reviewed, at a reviewer of their risk's level; low risk tasks are not.
4. Start of a plan: `<omi-squad> run --wave --plan docs/plans/<plan>.md`; later `<omi-squad> run --wave` (or `run OMI-12 [--profile P --model M --effort E]`) **in the background** (Bash `run_in_background`; dispatch, gate, review, merge). The squad changes the engineer profile by itself after two failed rounds, so `--profile` is only for a choice of main's own. Each task prints its stop line when it stops, before the command ends: watch the output, answer a question meanwhile:

| Stop line | Do |
|---|---|
| `<plan> clean` / `<plan> reviewed: ...` | show the user the plan and ask for approval |
| `<plan> findings: ...` | fix the plan or reject with a reason, write the answers file, run again with `--answers` |
| `<plan> plan_check: ...` | fix the lines, run again |
| `<plan> blocked: ...` / `quota` / `infra` | read the named file or tell the user; run again |
| `OMI-n merged: <sha>` / `merged: ... (M outside-Files finding(s) recorded: ...)` | next `run --wave`; when `next` is empty, the end-of-plan review; a detail naming outside-Files findings: plan a task for each (Files must list the path), `finding plan F-n --item OMI-m` |
| `OMI-n needs_decision: <q>` / `blocked: <q>` | answer it, or ask the user if it changes the design; when the answer changes only Files, `doc approve`, `import-plan`, then `gate OMI-n`. A contradiction with the project constraints always goes to the user; correct the plan (`doc approve`, `import-plan`) or the project file, then `fix OMI-n <file>` |
| `OMI-n findings: runs/OMI-n/review.md` | only a new `bug`, `risk` or `q` finding stops; nit-only reviews merge and their lines become board findings `F-n`. A `q` quoting a project constraint against the plan goes to the user, who corrects the plan or the file; never settle it in a fix file. With the tail `risks again in <file>`, follow the "Two rounds in a row" paragraph of `review-feedback` before writing the fix file |
| `OMI-n max_attempts: ...` | if the cause was outside the task (develop red), `fix OMI-n <file> --retry`; else split the task (`### Task 5.1`, then `split OMI-n`) or order it after another |
| `OMI-n stalled: ...` | read the run's last output in `/runs/OMI-n`; engineer stalled: `fix OMI-n <file>` with what to do differently, or `fix OMI-n <file> --profile P` to move the round to another engineer; reviewer stalled: `gate OMI-n` to run the review again |
| ``OMI-n locked: <path> (OMI-m), ...; rerun `<command>` after OMI-m merge`` | another item holds the file lock → wait for OMI-m to merge, then run the command the stop names |
| `OMI-n scope: <paths>; engineer's reason: ...` | the change is needed → add the path to the task's Files in the plan, `doc approve docs/plans/<plan>.md --repo <repo>`, `import-plan`, `init docs/plans/<plan>.md` again, then `gate OMI-n` (after `gate OMI-n`, a gate failure goes back to the engineer by itself); not needed → `fix OMI-n <file>` telling the engineer to undo it |
| `OMI-n refused: files-check against develop found ...` | fix the plan's Files, `doc approve docs/plans/<plan>.md --repo <repo>`, `import-plan`, `init docs/plans/<plan>.md`, then `run OMI-n` (the item is back to ready) |
| `OMI-n quota: ... resting until <ts>` | tell the user the reset time and the board's quota view (Settings tab); add or re-enable an account, or wait; then `run` again: it goes on at the stage the limit stopped |
| `OMI-n quota: ... off hours until <time> ...` | wait for that time and `run` again, or run the command it names; the hours are in Settings, profile |
| `OMI-n conflict: ...` / `gate_fail: ...` | an item you hand-queued (drained by `merge` or a live `run`): send the text to the engineer with `fix` (it counts as an attempt) |
| `<repo> suite_fail: ...` / `OMI-n suite_fail: ...` | a merged task broke a test its gate did not run: add a `bug` task with the failing files, and the missing test to its Files; for `OMI-n suite_fail` (from `review-plan`), then `review-plan` again |
| `quality-control <repo> passed` | `<omi-squad> release <repo>` (its gate finds the accepted report for HEAD). It may carry `not on real Docker: <ids>`: tell the user, the release writes them under `### Not verified` |
| `quality-control <repo> failed: <ids>` | each FAIL is a `bug` item with Files; run the bugs, then `<omi-squad> quality-control <repo>` again (re-checks only non-PASS criteria) |
| `quality-control <repo> cannot_check: <ids>` | list them to the user; on acceptance run `<omi-squad> quality-control accept <repo> [--criterion <id> ...] --reason "<text>"`, then release |
| `quality-control <repo> stalled: ... <n> of <m> criteria kept` | run `<omi-squad> quality-control <repo>` again: it asks only for the rest |
| any `quality-control` stop with `Docker changed during the run: ...` or `not removed: ...` | tell the user before the next run, which takes it for what was always there; remove nothing yourself. A `gone ... (this workspace's own)` needs no report when a task merged during the run: the merge removed its own group |
| `infra` / `refused` / `sync` | tell the user the cause and the one command that fixes it. `infra` parked: run the command the stop names (`resume with ...`) once the cause is fixed |

Gate failures and rebase conflicts reach you only for an item you hand-queued (`queue add`); in a run the engineer gets them. After a `queue add` while a run is live, check `status` for the item: that run drains it without printing its stop. After a killed command, run what `status` prints under orphaned (`gate OMI-n` or `fix OMI-n <file>`): it pushes the engineer's work first, then goes on from there. `refused: another command is running this item` → that command is still alive; wait for its stop line.

Agents write framework issues to `runs/OMI-n/framework-issues.md`; after each run its blocks go to the framework board (`field_feedback.workspace`). Info lines, not stops: `OMI-n reported to omi-framework: ...` → relay it to the user in your next message; `OMI-n framework issue refused (too much project detail): <file>` → rewrite that block in framework terms, file it with `framework-feedback`, then delete that block from `runs/OMI-n/framework-issues.md` (else the next collect reports it again); `framework issue not sent` / `framework issues kept` → tell the user where the file is.

## Sending work back

Write the answer or the findings to fix in `.omi/squad/runs/OMI-n/fix-<k>.md`, then
`<omi-squad> fix OMI-n .omi/squad/runs/OMI-n/fix-<k>.md` in the background. The same engineer
session resumes (`fix OMI-n <file> --profile P` moves the round to another engineer), then gate, review and merge continue. Findings you defer go to the board:
write them in `quick` form to a file and `omi_board.py finding add --item OMI-n --from <file>`
(see the `board` skill); later tasks on those files fix them along the way. To accept the remaining findings and merge without another round, defer them to the board, then `omi_board.py queue add OMI-n` and `<omi-squad> merge`. A gate refusal about lost comments, docstrings or `shortcut:` markers goes to the engineer like a test-loss refusal: send it back through `fix`.

Split an item that is too big: on a running one wait for its stop line; add the sub-tasks (in the plan `### Task 5.1:`, `doc approve`, `import-plan`, `init`; or `omi_board.py add task --parent`, then `move <sub-task> --stage ready`). When work had started, `<omi-squad> split OMI-n`, then the `fix` command it prints. The first sub-task's Files hold every file changed so far, and it must pass its gate alone.

## End of plan

When every task is merged, `<omi-squad> review-plan docs/plans/<plan>.md` in the background: one `quick` review of the plan's whole diff since `init`, written to the feature item's `review.md`. Filter it with `review-feedback`; findings you accept become `bug` items (`omi_board.py add bug ...`) and run like any task. A `q` quoting a project constraint against the plan goes to the user; the plan or the project file is corrected, never settled here. The feature is `in_review` until quality control runs (`in_qc`), and `done` only after quality control passed. A `bug` under the feature clears its plan review; a second `review-plan` after the fixes is optional and main decides; without one the board says `plan review to come` and quality control warns, and neither blocks the release. Then tell the user.

## Quality control

When the user says release, first `<omi-squad> quality-control <repo>` in the background: the
`quality-control-engineer` checks every feature in review, and every done one with work since the last release tag, against its written
acceptance criteria and writes `acceptance.md` for the current `develop` sha. `passed` → release below. `failed` → the bug items run like any task, then quality-control again (untouched PASS rows carry over). Each feature is `in_qc` while it runs and `done` only if every criterion passed.
`cannot_check` → list them to the user; only their explicit acceptance (`quality-control accept --reason`)
lets the release go, and the accepted rows land in the CHANGELOG under `### Not verified`. `omi_board.py squad-config set quality_control_docker on` (default `off`) checks on the host's real Docker; the user decides, as its agent can then reach every container, volume and file of the host.

## Release (only when the user says so)

`<omi-squad> release <repo>` (needs `gh` logged in, no task in flight): full suite, version from
Conventional Commits, `CHANGELOG.md`, push `develop`, PR `develop → main`, milestone. Then stop:
**the user merges the PR on GitHub.** After that, `<omi-squad> release finish <repo>` tags `main`,
syncs `develop` and closes the milestone. Never merge the PR yourself.

A repo with `.claude-plugin/marketplace.json` releases per plugin: each plugin folder changed since its
last `<name>-v*` tag gets its own version in `plugin.json`, its own `CHANGELOG.md`, milestone
`<name> <ver>` and tag `<name>-v<ver>` (the plugin that kept plain `v*` tags keeps them); one commit and
one PR for all of them.

## Watching and cleaning

- `<omi-squad> status`: every task with stage, slot, attempts, tokens and cost; totals; Docker
  resources held; blocked work kept with its branch and session.
- `run` stops the slots by itself when nothing is left (sessions of waiting tasks are kept); `<omi-squad> clean` removes what the squad left in Docker (`--all`: images too).
- Recovery after an interrupted command: `<omi-squad> status`, then the command each orphaned line
  names; `<omi-squad> merge` takes back an interrupted merge. Both go on to a stop line like `run`.
  `<omi-squad> sync` fast-forwards the host
  repo's `develop` from the hub (after each wave); never edit `develop` by hand while the squad runs.
