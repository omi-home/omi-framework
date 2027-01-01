# omi-squad

Runs the tasks of an approved plan with Claude Code agents in Docker: each engineer works in its own container on a `task/<KEY>` branch, what `omi-lint.py check --task` refuses when its run ends goes back to the same session (at most twice before each gate, not counted as an attempt), a gate first rebases `task/<KEY>` on the base branch and force-pushes it, then runs the same `omi-lint.py check --task` (the change against the task's Files, tests and comments, and the project's conventions) and the apps' verify commands (after a passing command whose `verify` entry names a `coverage` file, which is deleted before the command runs, `omi-lint.py untested` lists the added lines no test runs: in the run's `summary.md` and, at most 30 places, in the review request; a report only, which never changes the gate's result, and a coverage file that is missing or unreadable is named in the summary), a reviewer reads medium- and high-risk diffs (its request names the rule groups omi-lint ran without a violation, which it does not check again, the groups that are off, which it does, and that no linter ran when the changed apps have no linter command), and a merge queue fast-forwards `develop` one task at a time. The main Claude session is woken only when it has to decide. State lives in omi-board; `omi_squad.py` only calls its CLI.

## Install (project scope)

Run in the workspace folder that holds your repos, never in a repo root:

```bash
claude plugin marketplace add omi-home/omi-framework
claude plugin install omi-squad@omi-framework --scope project
```

Requires:
- Python 3.11+ (stdlib only), git, and omi-skills, omi-board plus omi-lint installed in the same workspace.
- Docker Desktop running. When it is off, commands stop with a clear message; there is no host runner.
- The environment variable `CLAUDE_CODE_OAUTH_TOKEN` (run `claude setup-token`, then `setx CLAUDE_CODE_OAUTH_TOKEN <token>` and open a new terminal). It is passed to containers by name only and is never written to a file.
- Every code repo the squad works on is a git repo with a `develop` branch.

## Configuration

Squad settings (runner, base branch, max parallel, max attempts, quota threshold), accounts and profiles live on omi-board: edit them with `omi_board.py squad-config ...` (`show`, `set`, `account`, `profile`) or on the board page's Settings tab. A fresh board starts with `develop`, 2 parallel, 2 attempts and the profiles `engineer` (sonnet, medium), `engineer-deep` (opus, high) and `reviewer` (opus, high). `<workspace>/.omi/omi-setting.json` keeps only `skills.apps`.

Migration from 0.2: a leftover `squad` section in `omi-setting.json` stops every command (exit 2) until you run `python omi-board/scripts/omi_board.py squad-config import-setting` once; it moves the section to the board and keeps `omi-setting.json.bak`.

`omi_squad.py` finds omi-board, omi-skills and omi-lint in this order: the variables `OMI_BOARD_DIR` / `OMI_SKILLS_DIR` / `OMI_LINT_DIR` (plugin folders), then the sibling folder in this repo (only a checkout has one), then the workspace's install in `~/.claude/plugins/installed_plugins.json`. Without omi-lint, `run`, `gate`, `fix` and `init` stop before a container starts.

For an app whose full verify suite takes above a minute, `.omi/omi-setting.json` can add `"related": {"run": "python3 -m pytest -n ${OMI_CPUS:-4} -q {tests}", "match": "omi-squad/tests/**/test_*.py"}` to a `verify` entry: `match` is one glob on paths relative to the app folder (`**` also matches no folder), and `run` holds `{tests}` once. The gate replaces `{tests}` with the sorted, quoted paths of the task's Files and the changed test files, runs nothing when no test matches (its summary says `no related tests: <command>`), and runs the whole command when a folder of tests or a non-test file in a `tests` folder changed (`conftest.py`, a helper or a fixture). Go needs no `related`: `go test` caches the packages that did not change. When a run goes idle, each repo with a `related` entry gets the full suite once on `develop` (after the sync and `stop_all`, in its own `suite-<repo>` group), keyed by the `develop` commit; if `develop` moved while it ran, it runs again on the new commit, and a second idle run with nothing merged skips it unless the last result was red: a red suite runs again at the end of the next run. A failure prints `suite_fail` with the failing lines and the commits merged since the last green suite.

Each gate container is limited to 2 to 4 CPUs of the host's share across the gate slots (never above the host's CPUs), in `--cpus` and `OMI_CPUS`. Set `OMI_GATE_CPUS` in the host environment to choose another limit for new gate containers (a whole number above 0, capped at the host's CPUs); a gate container that already exists keeps its limit. A pytest verify command can spread its tests with `-n ${OMI_CPUS:-4}`; the gate's summary shows each passed verify command's time and adds `slow gate: <n> s, above 300 s` when the commands of one gate take more than 300 s together (it never fails the gate).

## Commands

`python omi-squad/scripts/omi_squad.py [--root <workspace>] <command> [--json]`. Exit codes: `0` done; `1` user error; `2` bad root or config; `3` Docker, hub, harness or board unavailable; `10` stopped where main must decide.

| Command | Does |
|---|---|
| `setup` | once per workspace: `.claude/AGENTS.md` for main (if missing), main's skill deny list |
| `init <plan>` | check Docker and git, push each repo's `develop` to its hub (`.omi/squad/hub/<repo>.git`), mark the plan's tasks ready |
| `next` | ready tasks whose dependencies are done and whose files are free, with the level each runs at |
| `run <KEY>... \| --wave [--profile --model --effort]` | dispatch → omi-lint's violations back to the engineer → gate → review (medium or high risk) → merge queue for each task, in parallel, until each reaches a stop; then sync the host repos and stop the slots if nothing else runs |
| `fix <KEY> <file>` | resume the task's engineer session with the file (an answer or findings to fix), then continue from the gate |
| `split <KEY>` | hand a stopped item's work over to its first sub-task (branch, commits and session), then print the `fix` command that continues it |
| `review-draft <plan> --repo <repo> [--answers <file>]` | check the plan's files and lint with the scripts, then have an independent reviewer read the draft before approval; stops as `clean` / `reviewed` / `findings` / `plan_check` / `quota` / `infra` / `blocked`; `--answers` gives the answers to the last findings for round 2 |
| `review-plan <plan>` | one quick review of the finished plan's whole diff since `init`; records the parent's plan review as `running`, `open`, `clean` or `none` |
| `release <repo>` / `release finish <repo>` | full suite (each app's `verify` commands, then its `lint` commands), version, CHANGELOG, push develop, PR develop → main (needs `gh`); after the user merges it on GitHub: tag main, sync develop, close the milestone |
| `status` | every started task with stage, slot, attempts, tokens and cost; totals; Docker resources; kept work |
| `up` / `down` | build the image if needed and start the containers / `down` only stops them; groups and volumes stay until `clean` |
| `clean [--all]` | remove everything labelled for this workspace in Docker (`--all`: images and build cache too) |
| `collect <KEY>` / `gate <KEY>` / `merge` / `sync [<repo>]` | recovery steps of `run`, one at a time (`gate <KEY>` first rebases `task/<KEY>` on the base branch and force-pushes it) |

`run`, `fix` and `review-plan` print one line per stop: `merged`, `needs_decision`, `blocked`, `findings`, `max_attempts`, `infra`, `refused`, `sync` or `suite_fail`. `review-draft` prints `clean`, `reviewed`, `findings`, `plan_check`, `quota`, `infra` or `blocked`. A parent with a plan is `in_review` once its children are closed, `in_qc` while quality control checks it, and `done` only after quality control passed (or its open criteria were accepted).

## Layout

`scripts/omi_squad/` holds one folder per feature, each with `domain/` (pure rules), `use_cases/`, `ports.py` and `adapters/`: `agents` (agent runs, slots, task packets), `plan` (init, next, sync), `pipeline` (gate, review, merge, the run loop), `quality` (quality control), `release` and `workspace` (setup, status). `shared/` holds what several features use: `domain/` (settings model, errors, naming, paths) and `adapters/` (board client, Docker, git, harnesses, run state). `entry/` is the outside edge: `cli/` one file per command group, `wiring.py` binding adapters into each feature's ports, and `jobs/`, the scripts copied alone into the image at `/opt/omi/jobs`. Tests mirror it under `tests/`; whole-command scenarios are in `tests/e2e/`.

## Verified

Verified 2026-12-05 (dev folder, Claude Code 2.1.337 in the image, Docker Desktop 29.8.1 on Windows 11): a 3-task plan on a small Go repo (`sandbox/api`; two independent low-risk tasks, then one `Risk: high` task depending on both), run with `--root .` from the workspace.

| Step | Wall time | Agent runs | Cost (API pricing; the subscription is charged against its quota) |
|---|---|---|---|
| `run --wave` 1: OMI-2, OMI-3 in parallel, image built in this run (~45 s, layers cached) | 1 m 44 s | 2 engineers, Sonnet medium, ~20 s each | $0.073 + $0.065 |
| `run --wave` 2: OMI-4, high risk | 2 m 45 s | engineer-deep Opus high 111 s, reviewer Opus high 45 s | $0.483 + $0.269 |
| `review-plan` | 49 s | reviewer Opus high 47 s | $0.278 |

Total $1.17, 15.3k output tokens, about 1.0M cache-read tokens. Every task merged on the first attempt, and the host `develop` was fast-forwarded. After each wave `docker ps -a --filter label=omi.squad=<h>` was empty and no squad volume remained; only the image (1.9 GB) is kept. Claude Code woke main when each background run ended; no run lasted 30 min, so long waits are still untested.

The first run found three bugs, all fixed with tests: with a relative `--root` the hub path was read against the repo, so the post-wave sync failed; the finding pattern missed `L9-L22` ranges (the reviewer's own style), so OMI-4 merged with two nits without stopping and `review-plan` printed "no findings" over three (omi-board's `finding add` had the same range bug); and `review-plan` did not give the reviewer the plan, which lives in the workspace, not in the repo.

## Develop

```bash
python -m unittest discover -s omi-squad/tests -v   # from omi-framework/
```

Released 2026-12-05 as v0.1.0 (tag `omi-squad-v0.1.0`, with omi-board 0.1.2), installed from the marketplace in the workspace (project scope). In a fresh `claude -p` session, "Which skill would you use to run the approved plan's tasks?" → `omi-squad:squad` (it also named importing the plan with `omi-board:board` first).
