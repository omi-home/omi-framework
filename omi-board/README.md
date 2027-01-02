# omi-board

The workspace's task store, like a GitHub Project but local: work items, milestones, plan import, file locks, the merge queue, agent runs and review findings, in one SQLite file behind a non-interactive CLI. `omi-squad` (coming) and the main Claude session use only the CLI; the `board` skill teaches Claude when to run what.

## Install (project scope)

Run in the workspace folder that holds your repos, never in a repo root:

```bash
claude plugin marketplace add omi-home/omi-framework
claude plugin install omi-board@omi-framework --scope project
```

Start a new session to load the `board` skill. Requires Python 3.11+ (stdlib only).

## Where the data lives

- `<workspace>/.omi/board/board.db`: SQLite, WAL mode, `busy_timeout` 5 s, so parallel processes can write. Schema and erDiagram: [docs/database/board.md](docs/database/board.md).
- `<workspace>/.omi/board/backups/board-<UTC time>.db`: `import-plan` makes one when the board already has items; `backup` makes one on demand; the newest 10 are kept.
- `<workspace>/.omi/board/backups/board-before-v<n>-<UTC time>.db`: made before the first command upgrades an older board to schema v`<n>`; the stderr notice gives the path. These copies are never rotated out by `backup`.
- Item keys are `<prefix>-<n>` (`OMI-12`), findings `F-<n>`, feedback `FB-<n>`; numbers are never reused. The prefix is `board.idPrefix` in `.omi/omi-setting.json` (default `OMI`, 2–10 capital letters or digits).

To go back: stop every omi-board and squad command, install the older plugins, delete `board.db-wal` and `board.db-shm`, then copy the file over `board.db` (use the path from the notice in place of the example below). When several `board-before-v<n>` copies come from one upgrade, restore the oldest: the later ones were made of a board that was already partly upgraded.

PowerShell:

```powershell
Remove-Item .omi\board\board.db-wal, .omi\board\board.db-shm -ErrorAction SilentlyContinue
Copy-Item .omi\board\backups\board-before-v20-20261230T120000Z.db .omi\board\board.db -Force
```

POSIX shell:

```bash
rm -f .omi/board/board.db-wal .omi/board/board.db-shm
cp .omi/board/backups/board-before-v20-20261230T120000Z.db .omi/board/board.db
```

## Commands

`python omi-board/scripts/omi_board.py [--root <workspace>] <command> [--json] [--actor <who>]`. `--root` defaults to `CLAUDE_PROJECT_DIR`, else the current folder. `--actor` (default `main`) is written to the item's history.

| Command | Does |
|---|---|
| `add <kind> <title> [--body \| --body-file PATH] [--priority --risk --level --repo --parent --file <create\|modify\|test>:<path>]` | new item; kind `epic` (Epic), `feature` (FR), `nfr` (NFR), `change` (CR), `task`, `bug`, `chore`; priority `p0`–`p3` (default `p2`), risk `low\|medium\|high`, level `low\|medium\|high`. No body stores the kind's template; a body missing a required `## ` section is refused. An epic has no parent and holds only FR/NFR/CR; a task, bug or chore holds only tasks, one level, and a sub-task gets the repo of its group (another `--repo` is refused); `--file` is repeatable and gives the new item its Files |
| `template <kind>` | print the kind's body template (`## ` sections; `(optional)` ones may be left out) |
| `show <KEY>` / `list [--status --stage --kind --assignee --milestone --label --repo --deleted]` | read items; `list --deleted` lists deleted items newest first (takes no other filter); titles print with their type tag, `[FR] Login` (JSON keeps the bare title). A `todo` item prints `ready` or `waiting` (JSON keeps `status: "todo"` and adds `waits_for`); `--status` takes `ready`, `waiting`, `todo` (both) or any other status; `show` adds `waiting for: OMI-1` and, for an `in_review` parent with a plan, `plan review to come`, `plan review running`, `plan review: <n> open findings` or `waits for quality control`; without omi-squad nothing runs quality control, so a feature of a plan stays `in_review` after its last task: close it by hand with `move <KEY> --status done`; `show` of a deleted key prints `<key> deleted <date> by <actor>: <reason>` with kind and title (JSON `{"key", "deleted": {...}}`), while other commands refuse it with `unknown item <key> (deleted <date>)` |
| `edit <KEY> [--title --body --priority --risk --level --estimate --repo --parent --milestone]` | change fields; `none` clears risk, level, repo, parent, milestone; `--parent` follows the rules of `move --parent` |
| `move <KEY>... (--parent <KEY\|none> \| --status S \| --stage S) [--reason TEXT] [--children]` | with `--parent`, moves one or several items under a parent (or `--parent none` to detach), all or nothing: every bad key is named before any write; refused for a plan's task (`import-plan` would move it back), a `cancelled` parent, a parent of the wrong kind, or a parent equal to or below the item; a different repo is refused under a task, bug or chore, and moves with a warning on stderr under another parent (`quality control and the release work per repo`); several keys take only `--parent` (one key gives its changed fields, several a list). Otherwise a stage sets its status: `ready`→`todo`, `running`/`fixing`→`in_progress`, `gate`/`review`/`merging`→`in_review`, `done`→`done`; `waiting` (stopped where main must act) keeps the item's status; `blocked` keeps the stage; `--status ready` and `waiting` are refused because the board works them out from the dependencies (use `--status todo`); `--status cancelled` needs `--reason`, clears the stage, and is refused while an open task depends on the item. With open children it is refused (`<key> has open children: <keys>; add --children to cancel them too`); `--children` (only with `--status cancelled` on one key) cancels the open items below it with the same reason, all or nothing, and prints the cancelled keys |
| `delete <KEY>... --reason TEXT [--children] [--dry-run]` | delete `cancelled` items, with `--children` for a cancelled tree (each item below must be `cancelled` too); refused if an item outside depends on one or it holds a file lock, merge queue row or live squad sign, all or nothing; backs the board up first and prints `deleted: <keys>` then `backup: <path>` (JSON `{"deleted", "backup", "dry_run"}`); `--dry-run` lists the same keys and changes nothing; warns on stderr when a plan file still has the task |
| `plan-review <KEY> running\|open\|clean\|none [--findings N]` | record a parent's plan review (`none` clears it); `open` needs `--findings N` and the other states take no findings; refused unless the item is a `feature`, `nfr` or `change` with a plan; a new or reopened child clears it |
| `assign <KEY> <who>` / `history <KEY>` | assignee; field-by-field history |
| `label <KEY> <label> [--remove]` / `link <KEY> <spec\|plan\|design\|branch\|pr> <target>` / `depend <KEY> <ON_KEY> [--remove]` | relations; dependency cycles are refused |
| `milestone add <name> [--due YYYY-MM-DD]` / `milestone list` / `milestone close <name>` | milestones with open/done counts |
| `import-plan <plan.md> [--repo PATH]` | a plan becomes a feature (titled by its `# ` heading without ` Plan`) plus one task per `### Task <n>:`; `### Task <n>.<m>:` becomes a sub-task of Task `<n>` (one level only; its text stays as their introduction and its Files move to them); optional header lines `**Type:** nfr\|change` (the feature's kind), `**Epic:** OMI-n` (its parent epic) and `**Milestone:** <name>` (on the feature and every task; must exist). Re-import updates only what the plan owns and refuses a renumbered plan; a relative path is read from `--root`. Without `--repo` a re-import keeps the feature's repo, else the workspace's only app repo is used, and with none or several the import is refused and names the candidates |
| `hand-over <KEY> <SUB_KEY>` | hand a stopped item's work over to its first sub-task (called by omi-squad's `split`, not for use by hand) |
| `files-check <plan.md> --repo PATH` | lists what a plan's tasks miss, one line each, always exit 0: a test (in any `tests` folder of the repo, `.py`/`.mjs`/`.js`) that uses a file a task modifies, or that uses the module which registers its commands, but is in none of the task's Files and on no `- Unaffected: \`path\` (reason)` line; an importer or caller of a deleted or moved module or a changed function; a Modify path that is no file and no earlier task creates; also a path that starts with the repo's own folder; a step-file a step names that no Files line lists; a Run step that runs a whole test folder or runs test files serially. `--task` and `--tasks` take `5.1` as well as a whole task number. `--json` gives `{"missing": [...]}`: a test entry is `{task, test, module, line}`, an importer or caller `{task, kind: "importer"|"caller", path, module, line}`, a wrong path `{task, kind: "path", path, reason, line}`, a step-file `{task, kind: "step-file", path, line}`, a Run step `{task, step, folder}` or `{task, step, serial: true}` (plus `line`). `import-plan` prints the same lines as warnings, except those of done or cancelled tasks, which it only counts (`closed_warnings` in `--json`) |
| `lock <KEY>` / `unlock <KEY>` / `locks` | lock all of the files an item edits, or none; a conflict names file and holder |
| `queue add\|next\|requeue\|done <KEY>` / `queue list` | merge queue, one item `merging` at a time |
| `live beat <KEY>=<state> ...` / `live clear <KEY> ...` / `live list` | signs of life: `beat` writes one sign per key (`working`/`waiting_slot`), `clear` removes signs, `list` shows them |
| `agent-run add <KEY> [--slot --profile --skills '<json>' --harness --model --effort --session --input-tokens --output-tokens --cache-read-tokens --cache-creation-tokens --cost --duration-ms --outcome --account]` / `agent-run list [<KEY>]` | cost of each agent run, with totals |
| `squad-config ...` | omi-squad settings, accounts and profiles; see [squad-config](#squad-config) |
| `finding add\|list\|show\|match\|plan\|release\|resolve\|dismiss` | review findings that do not block a merge (see the `board` skill) |
| `field-feedback add --kind bug\|change\|idea --title T --body-file F\|- [--project NAME] [--blocked] [--redact WORD ...]` | file a framework report from a project: sanitized (refused with too much project detail), key `FB-n`, a repeat of an open report adds an occurrence |
| `feedback list [--status --plugin]` / `show <KEY>` / `plan <KEY> --item <ITEM>` / `dismiss <KEY> --reason TEXT` / `same <KEY> <KEY>` / `adopt <ITEM> [--kind --plugin]` | framework feedback reports `FB-n`: `list` columns KEY KIND STATUS PLUGIN SEEN FIXES TITLE; `plan` links a fix by hand, `dismiss` closes with a reason, `same` joins a duplicate onto another report, `adopt` moves an old item into feedback |
| `doc sync` / `doc list [--kind --status]` / `doc show <ref> [--version n]` / `doc diff <ref> [--from n --to m]` | specs, plans and designs of `docs/` snapshotted as versions (a new one only when the sha256 changes; the files are never written). `list` columns KIND STATUS CHANGED REVIEW VERSIONS PATH TITLE; `CHANGED` is `yes` when edited since approval, `missing` when the file is gone; `REVIEW` is `clean`, `answered`, `open <n>`, `skipped` or `-`. `<ref>` is a workspace-relative path or an id |
| `doc approve <path> [--by user] [--no-review "<reason>"]` / `doc supersede <old> --by <new>` | approve the path's latest version (it is synced first); a plan without a review is refused, `--no-review "<reason>"` approves it and records the reason; mark a document superseded. Unknown ref: exit 1 `omi-board: no document <ref>` |
| `doc review-add <plan> --version N --round 1\|2 --from <file>` / `doc review-answer <plan> --from <file>` / `doc review-show <plan>` | record a review of a plan version, answer every finding of the latest review (`<n>: fixed` or `<n>: rejected: <reason>`), show a plan's review and what it still needs; `-` reads stdin |
| `backup` | copy the board into `backups/` |

### squad-config

Secrets go only by stdin (`--secret -`), never in argv; `account secret <name>` prints one.

| Command | Does |
|---|---|
| `squad-config show` / `set <key> <value>` | settings, accounts (secret hints only) and profiles / change one setting |
| `squad-config pick <profile>` / `pick --role R --level L` | the account a run of that profile (or of the first profile of that role + level that can run) uses now; a `quota:` error when none is usable |
| `squad-config import-setting` | move `.omi/omi-setting.json` `squad` onto an empty board (backup `omi-setting.json.bak`). Run it only once omi-squad reads its config from the board |
| `squad-config account add\|edit\|remove\|move\|list` | accounts (`--kind subscription\|api`); `edit --disable\|--enable` turns one off or on by hand, `--rename` renames it; `move <name> <n>` sets a subscription's priority |
| `squad-config account secret <name>` | print the account's secret |
| `squad-config account rest <name> --until <time> --error <text>` | mark an account resting until a time (`none` clears) |
| `squad-config account usage <name> --event -` | record the `rate_limit_event` lines of a run (stream-json on stdin) |
| `squad-config account refresh <name>` | refresh a subscription's quota: the usage endpoint, else one `max_tokens: 0` request |
| `squad-config account models <name> [--add --remove --fast --no-fast --fetch]` | an account's models and fast model; `--fetch` prints the provider's model names and saves nothing |
| `squad-config profile add\|edit\|remove\|move <name> <n>\|list` | agent profiles: role, harness, model, effort, pinned account (`--account none` unpins; `--level low\|medium\|high`; `edit` takes `--disable\|--enable` to turn a profile off or on); `--off-hours "mon-fri 08:00-11:00,13:00-17:00"` (local time, `none` clears): inside them `pick --role --level` passes the profile by, `pick <name>` does not; `move <name> <n>` sets the position inside its role + level (1 = tried first). One profile per role is required; omi-squad picks by role + level |

Exit codes: `0` success; `1` user error (unknown key, bad value, lock conflict, empty queue), one `omi-board: ...` line on stderr; `2` bad root (a git repo root) or bad `.omi/omi-setting.json`; `3` database busy (another process held the write lock over 5 s; nothing was written, retry).

## Web view

`python omi-board/scripts/omi_board.py [--root <workspace>] web [--port 8765] [--no-open]` serves a live page on `127.0.0.1` (default port 8765; if busy it tries the next, up to 8774) and opens it in the browser. It needs no network: no CDN, fonts or build step.

It shows the squad strip (one workflow row per task in flight: Ready → Engineer → Gate → Review → Merge → Done, with agent, model · effort, clocks and rework loops; agents, merge queue, cost and progress beside it), then **Kanban** (default, key `1`: Todo, In progress, In review, Blocked; done tasks leave the board) or **Hierarchy** (key `2`: epics, then their FR/NFR/CR items with progress and tasks, done included; items without an epic under "No epic"), an activity list, and a detail panel per item (click a row or card; `Esc` closes). Filters (milestone, repo, kind), search and the view are kept in the URL hash. The page updates itself over server-sent events.

It is read-only: the board is opened with `mode=ro`, nothing is created or migrated, and any request other than GET answers 405. With no board yet, the command exits 1.

The page code lives under `scripts/omi_board/web/`: `main.js` is the entry, and each feature (`board/`, `filters/`, `markdown/`, `settings/`, `quota/`, `shared/`) splits into `model/` (pure), `use-cases/`, `api/` (fetch only) and `components/` (HTML/DOM).

## JSON contract

Command names, flags and the JSON they print with `--json` are a contract with `omi-squad`. A change to any of them bumps the omi-board version and keeps the old form working for one release. JSON is UTF-8 on stdout; errors never go to stdout.

## Develop

```bash
python -m unittest discover -s omi-board/tests -v   # from omi-framework/
```

The browser smoke test loads the real board page in Chromium (`tests/e2e/web/page_smoke.browser.mjs`); it needs `playwright` installed (the squad browser image has it) and skips when playwright is absent unless `OMI_GATE_BROWSER=1` is set, in which case it fails:

```bash
OMI_GATE_BROWSER=1 node --test omi-board/tests/e2e/web/page_smoke.browser.mjs   # from omi-framework/
```

## Verified

Verified 2026-12-04 (v0.1.0, installed from the marketplace in the workspace, project scope): `import-plan` on the omi-board core plan created 10 items (1 feature, 9 tasks) with risks, shared-file dependencies and no `missing`. In a fresh `claude -p` session, "Which skill would you use to see the open work items?" → `omi-board:board`; asked to show the open items, the session ran the CLI through the skill, listed all 10 items and changed nothing. The test board was removed afterwards. A bug found in that session, fixed in 0.1.1: prose after the paths of a Files bullet (`setUp` in that plan's Task 4) was stored as a file; the path list now ends at the bullet's first sentence end.

0.1.1 also fixes a race found while testing that fix: when several processes created the board at once, switching it to WAL failed at once (about 4% of 8 parallel first opens) because SQLite skips busy_timeout there; the switch now retries for 5 s. 8 parallel first opens x 60 rounds: 20 failures before, 0 after.

0.1.2 fixes a bug found in the first real omi-squad run (2026-12-05): a quick review finding located with a line range (`file.go:L9-L22`) was not read; ranges are now accepted.
