# omi-squad

Runs the tasks of an approved plan with Claude Code agents in Docker: each engineer works in its own container on a `task/<KEY>` branch, a gate checks scope, tests and omi-check, a reviewer reads high-risk diffs, and a merge queue fast-forwards `develop` one task at a time. The main Claude session is woken only when it has to decide. State lives in omi-board; `omi_squad.py` only calls its CLI.

## Install (project scope)

Run in the workspace folder that holds your repos, never in a repo root:

```bash
claude plugin marketplace add omi-home/omi-framework
claude plugin install omi-squad@omi-framework --scope project
```

Requires:
- Python 3.11+ (stdlib only), git, and omi-skills plus omi-board installed in the same workspace.
- Docker Desktop running. When it is off, commands stop with a clear message; there is no host runner.
- The environment variable `CLAUDE_CODE_OAUTH_TOKEN` (run `claude setup-token`, then `setx CLAUDE_CODE_OAUTH_TOKEN <token>` and open a new terminal). It is passed to containers by name only and is never written to a file.
- Every code repo the squad works on is a git repo with a `develop` branch.

## Configuration

Section `squad` of `<workspace>/.omi/omi-setting.json`; every key is optional:

```json
"squad": {
  "runner": "docker",
  "baseBranch": "develop",
  "maxParallel": 2,
  "maxAttempts": 2,
  "harnesses": {"claudecode": {"auth": "subscription"}},
  "profiles": {
    "engineer":      {"harness": "claudecode", "role": "engineer", "model": "sonnet", "effort": "medium"},
    "engineer-deep": {"harness": "claudecode", "role": "engineer", "model": "opus",   "effort": "high"},
    "reviewer":      {"harness": "claudecode", "role": "reviewer", "model": "opus",   "effort": "high"}
  }
}
```

`omi_squad.py` finds omi-board and omi-skills in this order: the variables `OMI_BOARD_DIR` / `OMI_SKILLS_DIR` (plugin folders), the workspace's install in `~/.claude/plugins/installed_plugins.json`, then the sibling folder in this repo.

## Commands

`python omi-squad/scripts/omi_squad.py [--root <workspace>] <command> [--json]`. Exit codes: `0` done; `1` user error; `2` bad root or config; `3` Docker, hub, harness or board unavailable; `10` stopped where main must decide.

| Command | Does |
|---|---|

## Develop

```bash
python -m unittest discover -s omi-squad/tests -v   # from omi-framework/
```
